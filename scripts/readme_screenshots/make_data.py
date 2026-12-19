"""Write a synthetic, plausible Garmin export for README screenshots.

No real person's data: a made-up athlete whose fitness rises over a year.
"""

import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
out = Path(sys.argv[1])
streams = out / 'activity_streams'
streams.mkdir(parents=True, exist_ok=True)

END = dt.date.today() - dt.timedelta(days=1)
START = END - dt.timedelta(weeks=52)
HR_REST0, HR_MAX = 54.0, 191.0


def vmax_on(day):
    """Velocity at VO2max in m/s, improving over the year."""
    f = (day - START).days / 365
    return 4.25 + 0.35 * f - 0.08 * f**2


def segments(kind, vmax):
    """(seconds, speed) blocks for one session."""
    easy = 0.66 * vmax
    if kind == 'easy':
        return [(int(rng.uniform(35, 55) * 60), easy * rng.uniform(0.97, 1.04))]
    if kind == 'long':
        return [(int(rng.uniform(80, 115) * 60), easy * rng.uniform(0.97, 1.02))]
    if kind == 'tempo':
        return [(900, easy), (int(rng.uniform(18, 26) * 60), 0.86 * vmax), (600, easy)]
    if kind == 'intervals':
        s = [(900, easy)]
        for _ in range(5):
            s += [(int(1000 / (0.97 * vmax)), 0.97 * vmax), (120, 0.5 * vmax)]
        return s + [(600, easy)]
    return [  # a 5 km race
        (600, easy),
        (int(5000 / (0.95 * vmax)), 0.95 * vmax),
        (300, 0.55 * vmax),
    ]


def stream(day, kind):
    """One second-by-second stream for a session on `day`."""
    vmax = vmax_on(day)
    hr_rest = HR_REST0 - 5 * (day - START).days / 365
    speed = np.concatenate([np.full(n, v) for n, v in segments(kind, vmax)])
    n = len(speed)
    speed = speed * (
        1 + 0.025 * rng.standard_normal(n).cumsum() / np.sqrt(np.arange(1, n + 1))
    )
    t = np.arange(n, dtype=float)
    dist = np.cumsum(speed)
    alt = 20 + 12 * np.sin(dist / 900) + 6 * np.sin(dist / 260 + 1.3)
    grade = np.gradient(alt, dist, edge_order=1)
    grade = np.clip(np.nan_to_num(grade), -0.15, 0.15)
    speed = speed * (1 - 1.8 * grade)
    dist = np.cumsum(speed)
    frac = 0.06 + 0.92 * (speed / vmax) + 2.5 * grade + 0.045 * (t / 3600)
    target = hr_rest + np.clip(frac, 0.3, 1.0) * (HR_MAX - hr_rest)
    hr = np.empty(n)
    hr[0] = hr_rest + 30
    for i in range(1, n):
        hr[i] = hr[i - 1] + (target[i] - hr[i - 1]) / 25
    hr = np.round(hr + rng.normal(0, 1.2, n))
    cadence = np.round(78 + 6 * (speed / vmax) + rng.normal(0, 1, n))
    return pd.DataFrame(
        {
            'timestamp': [f'{day}T06:30:00'] * n,
            'elapsed_s': t,
            'distance_m': dist,
            'lat': np.nan,
            'lon': np.nan,
            'altitude_m': alt,
            'speed_mps': speed,
            'pace_s_per_km': 1000 / speed,
            'hr': hr,
            'cadence': cadence,
            'power_w': np.nan,
            'vertical_oscillation_mm': np.round(
                8.6 - 0.6 * speed / vmax + rng.normal(0, 0.15, n), 1
            ),
            'ground_contact_ms': np.round(
                260 - 40 * speed / vmax + rng.normal(0, 4, n)
            ),
        }
    )


WEEK = {1: 'tempo', 3: 'intervals', 4: 'easy', 6: 'long', 0: 'easy'}
NAMES = {
    'easy': 'Easy Run',
    'long': 'Long Run',
    'tempo': 'Tempo',
    'intervals': '5 x 1 km',
    'race': 'Park 5K',
}
acts, well = [], []
aid = 1000
day = START
while day <= END:
    kind = WEEK.get(day.weekday())
    if day.weekday() == 5 and day.day <= 7:
        kind = 'race'
    week_no = (day - START).days // 7
    if kind and rng.random() < 0.9 and not (40 <= week_no <= 41):  # a fortnight away
        aid += 1
        s = stream(day, kind)
        s.to_csv(streams / f'{aid}.csv', index=False)
        dur = float(s.elapsed_s.iloc[-1] + 1)
        distance = float(s.distance_m.iloc[-1])
        acts.append(
            {
                'activity_id': aid,
                'start_time_local': f'{day} 06:30:00',
                'activity_name': NAMES[kind],
                'activity_type': 'running',
                'distance_m': round(distance, 1),
                'duration_s': dur,
                'moving_duration_s': dur,
                'avg_pace_s_per_km': round(1000 * dur / distance, 1),
                'avg_speed_mps': distance / dur,
                'max_speed_mps': float(s.speed_mps.max()),
                'avg_hr': round(float(s.hr.mean())),
                'max_hr': float(s.hr.max()),
                'avg_cadence': round(2 * float(s.cadence.mean())),
                'max_cadence': 2 * float(s.cadence.max()),
                'avg_stride_length_cm': round(
                    100 * distance / dur / (2 * s.cadence.mean() / 60), 1
                ),
                'elevation_gain_m': round(
                    float(np.clip(np.diff(s.altitude_m), 0, None).sum()), 1
                ),
                'elevation_loss_m': round(
                    float(np.clip(-np.diff(s.altitude_m), 0, None).sum()), 1
                ),
                'calories': round(distance / 1000 * 62),
                'avg_power_w': None,
                'training_effect_aerobic': None,
                'training_effect_anaerobic': None,
                'vo2max': round(44 + 4 * (day - START).days / 365),
                'avg_ground_contact_ms': round(float(s.ground_contact_ms.mean())),
                'avg_vertical_oscillation_mm': round(
                    float(s.vertical_oscillation_mm.mean()), 1
                ),
                'temperature_c': round(float(rng.normal(16, 5)), 1),
            }
        )
    f = (day - START).days / 365
    sleep = rng.normal(7.2, 0.7) * 3600
    well.append(
        {
            'date': str(day),
            'resting_hr': round(HR_REST0 - 5 * f + rng.normal(0, 1.5)),
            'max_hr': None,
            'avg_stress': round(rng.normal(30, 7)),
            'sleep_duration_s': round(sleep),
            'deep_sleep_s': round(0.18 * sleep),
            'light_sleep_s': round(0.55 * sleep),
            'rem_sleep_s': round(0.22 * sleep),
            'awake_s': round(0.05 * sleep),
            'sleep_score': round(rng.normal(78, 8)),
            'body_battery_high': round(rng.normal(85, 8)),
            'body_battery_low': round(rng.normal(25, 8)),
            'hrv_avg_ms': round(rng.normal(52 + 10 * f, 5)),
            'hrv_status': 'BALANCED',
            'steps': round(rng.normal(11000, 2500)),
            'floors': round(rng.normal(8, 3)),
            'vo2max_running': round(44 + 4 * f),
            'weight_kg': round(rng.normal(58, 0.4), 1),
        }
    )
    day += dt.timedelta(days=1)

pd.DataFrame(acts).to_csv(out / 'activities.csv', index=False)
pd.DataFrame(well).to_csv(out / 'wellness_daily.csv', index=False)
print(len(acts), 'runs')
