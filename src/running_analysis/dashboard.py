"""The dashboards' data: one JSON-safe view-model per screen set.

The analysis used to end in two documents. It now ends in two payloads —
``dashboard.json`` for Today / Runs / Trends / Details and
``race_dashboard.json`` for Race — that the app draws and redraws. Everything
that is a decision about what to show lives here rather than in the app:
which runs count as recent, which three changes make the list, how a pace is
written. The page never formats a number; every displayed value is carried
twice, raw for a chart's scale and as a ``label`` for text.

The rule for the main screen is *the verdict and the action, with the number
one click behind it*. Main-screen text is therefore drawn only from the
``summary`` / ``action`` / ``advice`` fields the producing modules write for
that purpose — this module never truncates or rewrites their prose — and the
technical numbers travel in ``details`` with their confidence tiers.

JSON-safety is enforced here, at the producer: every pandas and numpy value is
converted before return, and NaN becomes ``null``.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import fields, is_dataclass

import numpy as np
import pandas as pd

from . import daily as daily_mod
from . import endurance as endurance_mod
from . import formatting as fmt
from . import glossary, norms
from . import insights as insights_mod
from . import recovery as recovery_mod
from .config import DEFAULTS, AnalysisConfig
from .insights import CRITICAL, GOOD, NEUTRAL, WARNING
from .schema import SCHEMA_VERSION

#: Technical labels that never appear in main-screen text. The idea is said in
#: words there; the name lives in the hover gloss and in Details.
BANNED_JARGON = (
    'ACWR',
    'TRIMP',
    'EF',
    'decoupling',
    'VDOT',
    'D′',
    "D'",
    'perf index',
    'performance index',
)

_TIER_RANK = {CRITICAL: 0, WARNING: 1, NEUTRAL: 2, GOOD: 3}


# --- JSON safety -------------------------------------------------------------


def _num(value) -> float | None:
    """A finite float, or ``None`` for blanks, NaN and anything non-numeric."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except TypeError, ValueError:
        return None
    return out if math.isfinite(out) else None


def _round(value, digits: int = 1) -> float | None:
    """Round a value for the payload, or ``None`` when it is not a number."""
    out = _num(value)
    return None if out is None else round(out, digits)


def to_json_safe(obj):
    """Convert a nested structure into plain JSON types.

    Args:
        obj: Any mix of dicts, lists, tuples, dataclasses, pandas and numpy
            scalars, timestamps and dates.

    Returns:
        The same structure built only from ``dict``/``list``/``str``/``int``/
        ``float``/``bool``/``None``, with NaN and infinities as ``None``.
    """
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if obj is pd.NaT:
        return None
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        return _num(obj)
    if isinstance(obj, pd.Timestamp):
        return None if pd.isna(obj) else obj.isoformat()
    if isinstance(obj, (dt.datetime, dt.date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_json_safe(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [to_json_safe(v) for v in obj.tolist()]
    if is_dataclass(obj):
        return {f.name: to_json_safe(getattr(obj, f.name)) for f in fields(obj)}
    try:
        if pd.isna(obj):
            return None
    except TypeError, ValueError:
        pass
    return str(obj)


# --- value pairs: raw for the chart, label for the text ----------------------


def _pace(s_per_km) -> dict | None:
    value = _num(s_per_km)
    if value is None or value <= 0:
        return None
    return {'s_per_km': round(value, 1), 'label': fmt.fmt_pace(value)}


def _band(zone) -> dict | None:
    if not zone:
        return None
    fast, slow = _num(zone[0]), _num(zone[1])
    if fast is None or slow is None:
        return None
    return {
        'fast_s': round(fast, 1),
        'slow_s': round(slow, 1),
        'label': fmt.fmt_pace_range(fast, slow),
    }


def _km(km, digits: int = 1) -> dict | None:
    value = _num(km)
    if value is None:
        return None
    return {'km': round(value, 2), 'label': f'{value:.{digits}f} km'}


def _duration(seconds) -> dict | None:
    value = _num(seconds)
    if value is None:
        return None
    return {'s': round(value), 'label': fmt.fmt_duration(value)}


def _date(value) -> str | None:
    if value is None:
        return None
    try:
        stamp = pd.Timestamp(value)
    except TypeError, ValueError:
        return None
    return None if pd.isna(stamp) else stamp.strftime('%Y-%m-%d')


class _Terms:
    """Collects the glossary terms the payload refers to."""

    def __init__(self) -> None:
        self.keys: set[str] = set()

    def ref(self, key: str) -> str:
        """Record ``key`` as used and hand it back."""
        if glossary.term(key) is not None:
            self.keys.add(key)
        return key

    def payload(self) -> dict:
        """Every referenced term, ready for hover text and the full entry."""
        out = {}
        for key in sorted(self.keys):
            t = glossary.term(key)
            out[key] = {
                'name': t.name,
                'unit': t.unit,
                'short': t.short,
                'definition': t.definition,
                'direction': t.direction,
                'direction_phrase': glossary.direction_phrase(t.direction),
                'improve_label': glossary.improve_label(t.direction),
                'improve': t.improve,
                'improve_source': t.improve_source,
                'reference': t.reference,
                'source': t.source,
            }
        return out


# --- the week -----------------------------------------------------------------


def _session(session, terms: _Terms) -> dict:
    terms.ref('pace_zones')
    return {
        'name': session.name,
        'count': session.count,
        'detail': session.detail,
        'note': session.note,
        'zone': session.zone,
        'distance': _km(session.km, 0),
        'pace': _band(session.pace),
    }


def _run_times(detail: pd.DataFrame) -> pd.Series:
    return pd.to_datetime(detail['start_time_local'], errors='coerce')


def _changes(plan, found, reads, cfg: AnalysisConfig) -> list[dict]:
    """Merge the runs' recurring fixes with the findings that ask for action.

    At most ``cfg.dashboard_max_changes``, de-duplicated on topic, ranked by
    tier and then by how many runs asked for it.
    """
    window = min(len(reads), cfg.report_recent_runs)
    out: dict[str, dict] = {}
    for fix in plan.fixes if plan is not None else []:
        key = fix.topic or fix.verdict
        out[key] = {
            'key': key,
            'text': fix.advice,
            'tier': fix.tier,
            'because': f'{fix.runs} of your last {window} runs: '
            f'{fix.verdict[0].lower() + fix.verdict[1:]}.',
            'runs': fix.runs,
            'run_ids': list(fix.activity_ids),
            'confidence': 'observed',
        }
    for insight in found:
        if insight.tier not in (WARNING, CRITICAL) or not insight.action:
            continue
        current = out.get(insight.key)
        if current is not None:
            if _TIER_RANK[insight.tier] < _TIER_RANK.get(current['tier'], 2):
                current['tier'] = insight.tier
            continue
        out[insight.key] = {
            'key': insight.key,
            'text': insight.action,
            'tier': insight.tier,
            'because': insight.summary or insight.title,
            'runs': 0,
            'run_ids': [],
            'confidence': insight.confidence,
        }
    seen_text: set[str] = set()
    ranked = []
    for item in sorted(
        out.values(), key=lambda c: (_TIER_RANK.get(c['tier'], 2), -c['runs'])
    ):
        if item['text'] in seen_text:
            continue
        seen_text.add(item['text'])
        ranked.append(item)
    return ranked[: cfg.dashboard_max_changes]


def _this_week(detail: pd.DataFrame, today: dt.date) -> pd.DataFrame:
    if detail is None or detail.empty:
        return pd.DataFrame()
    monday = pd.Timestamp(today - dt.timedelta(days=today.weekday()))
    end = pd.Timestamp(today) + pd.Timedelta(1, unit='D')
    times = _run_times(detail)
    return detail[(times >= monday) & (times < end)]


def _easy_share(plan, week_runs: pd.DataFrame, cfg: AnalysisConfig) -> dict:
    """How easy the week should be, and how easy it has been, in words."""
    target = cfg.easy_share_target
    if plan.volume_km and plan.easy_km is not None:
        target = plan.easy_km / plan.volume_km
    done = _done_easy_share(week_runs)
    if done is None:
        tier = NEUTRAL
        text = 'Nothing run yet this week.'
    elif done >= target - 0.02:
        tier = GOOD
        text = f'{done * 100:.0f}% easy so far: on target.'
    else:
        tier = WARNING
        text = f'{done * 100:.0f}% easy so far: run the next ones slower.'
    return {
        'target': round(target, 3),
        'target_label': f'{target * 100:.0f}%',
        'done': done,
        'tier': tier,
        'text': text,
    }


def _done_easy_share(week_runs: pd.DataFrame) -> float | None:
    shares = insights_mod.intensity_shares(week_runs) if not week_runs.empty else {}
    return _round(shares.get('easy'), 3) if shares else None


def _schedule(schedule, detail, reads_by_id, today: dt.date, terms) -> list[dict]:
    if schedule is None or not schedule.days:
        return []
    # the weeks ahead pass no runs: none can have been run yet
    week_runs = _this_week(detail, today)
    by_day: dict[str, list] = {}
    if not week_runs.empty:
        for _, row in week_runs.iterrows():
            by_day.setdefault(_date(row['start_time_local']), []).append(row)
    out = []
    for day in schedule.days:
        iso = day.date.isoformat()
        runs = by_day.get(iso, [])
        done = None
        if runs:
            km = sum(_num(r.get('distance_m')) or 0.0 for r in runs) / 1000.0
            last = reads_by_id.get(str(runs[-1].get('activity_id')))
            done = {
                'distance': _km(km),
                'tier': last.tier if last else NEUTRAL,
                'verdict': last.verdict if last else None,
                'activity_ids': [str(r.get('activity_id')) for r in runs],
            }
        if day.pace:
            terms.ref('pace_zones')
        out.append(
            {
                'date': iso,
                'weekday': day.weekday,
                'kind': day.kind,
                'session': day.session,
                'distance': _km(day.km, 0),
                'pace': _band(day.pace),
                'zone': day.zone,
                'detail': day.detail,
                'note': day.note,
                'is_today': day.date == today,
                'past': day.date < today,
                'done': done,
            }
        )
    return out


def _week(results: dict, cfg: AnalysisConfig, terms: _Terms) -> dict | None:
    plan = results.get('plan')
    if plan is None:
        return None
    detail = results['detail']
    reads = results.get('readouts') or []
    reads_by_id = {r.activity_id: r for r in reads}
    today = _today(results)
    week_runs = _this_week(detail, today)
    done_km = (
        float(pd.to_numeric(week_runs['distance_m'], errors='coerce').sum()) / 1000.0
        if not week_runs.empty
        else 0.0
    )
    schedule = results.get('schedule')
    today_plan = results.get('today_plan')
    terms.ref('easy_share')
    return {
        'stance': plan.stance,
        'tier': plan.tier,
        'headline': plan.headline,
        'summary': plan.summary,
        'reasons': plan.reasons,
        'volume_line': plan.volume_line,
        'intensity_line': plan.intensity_line,
        'volume': {
            'target': _km(plan.volume_km, 0),
            'done': _km(done_km),
            'easy': _km(plan.easy_km, 0),
            'quality': _km(plan.quality_km, 0),
            'easy_share': _easy_share(plan, week_runs, cfg),
            'week_start': (today - dt.timedelta(days=today.weekday())).isoformat(),
        },
        'next_run': _next_run(results, plan, today),
        'readiness': (
            {
                'level': today_plan.readiness.level,
                'tier': today_plan.readiness.tier,
                'text': today_plan.readiness.text,
            }
            if today_plan is not None
            else None
        ),
        'sessions': [_session(s, terms) for s in plan.sessions],
        'run_days': {
            'source': schedule.source if schedule else 'habit',
            'days': schedule.run_days if schedule else [],
            'long_day': schedule.long_day if schedule else None,
            'notes': schedule.notes if schedule else [],
        },
        'schedule': _schedule(schedule, detail, reads_by_id, today, terms),
        'month': _month(results, terms),
        'changes': _changes(plan, results.get('insights') or [], reads, cfg),
    }


def _next_run(results: dict, plan, today: dt.date) -> dict:
    """What to run next: the schedule's own next day, so the two agree.

    The plan's own choice from the menu stands in when nothing could be placed
    on days.
    """
    today_plan = results.get('today_plan')
    change = today_plan.change if today_plan else None
    weeks = [w.schedule for w in results.get('ahead') or []]
    days = [d for week in weeks if week is not None for d in week.days]
    now = next((d for d in days if d.date == today), None)
    if change and now is not None and now.kind == 'rest':
        day = now
    else:
        day = daily_mod.next_day(weeks, results['detail'], today)
    if day is None:
        session = plan.next_session
        tired = today_plan is not None and today_plan.readiness.level in (
            daily_mod.STRAINED,
            daily_mod.REST_DAY,
        )
        why = plan.next_run_reason
        if tired and session is not None and session.zone != 'E':
            session = next((s for s in plan.sessions if s.zone == 'E'), None)
            why = 'Easy until your overnight numbers are back in their normal range.'
        return {
            'title': _sized(session.name, session.km) if session else plan.next_run,
            'when': None,
            'pace': _band(session.pace) if session else None,
            'zone': session.zone if session else None,
            'why': why,
            'planned': None,
        }
    is_today = day.date == today
    ahead = (day.date - today).days
    when = (
        'Today'
        if is_today
        else 'Tomorrow'
        if ahead == 1
        else f'{day.date:%A}'
        if ahead < 7
        else f'{day.date:%a} {_day_label(day.date)}'
    )
    return {
        'title': 'Rest day' if day.kind == 'rest' else _sized(day.session, day.km),
        'when': when,
        'pace': _band(day.pace),
        'zone': day.zone,
        'why': change if is_today and change else day.note,
        'planned': today_plan.planned if is_today and change else None,
    }


def _sized(name: str, km: float | None) -> str:
    return f'{name}, about {km:.0f} km' if km else name


def _day_label(day: dt.date) -> str:
    return f'{day.day} {day:%b}'


def _date_label(value) -> str:
    """A date for a table spanning years, e.g. ``'15 Dec 2026'``."""
    day = pd.Timestamp(value)
    return fmt.MISSING if pd.isna(day) else f'{_day_label(day)} {day.year}'


_PHASE_LABELS = {'base': 'Base', 'build': 'Build', 'peak': 'Peak', 'taper': 'Taper'}


def _month(results: dict, terms: _Terms) -> dict:
    """The weeks after this one, each on its days."""
    today = _today(results)
    weeks = []
    for week in (results.get('ahead') or [])[1:]:
        end = week.week_start + dt.timedelta(days=6)
        label = 'Recovery' if week.recovery else _PHASE_LABELS.get(week.phase)
        weeks.append(
            {
                'week_start': week.week_start.isoformat(),
                'dates_label': f'{_day_label(week.week_start)} – {_day_label(end)}',
                'phase': week.phase,
                'phase_label': label,
                'volume': _km(week.volume_km, 0),
                'note': week.note,
                'sessions': [_session(s, terms) for s in week.sessions],
                'schedule': _schedule(week.schedule, None, {}, today, terms),
                'schedule_notes': week.schedule.notes,
            }
        )
    return {
        'weeks': weeks,
        'summary': (
            'A forecast: every sync re-plans these weeks from what you actually ran.'
            if results.get('race_block')
            else 'These weeks repeat this week’s target. Add a race and they '
            'build towards it instead.'
        ),
    }


def _countdown(results: dict, terms: _Terms) -> dict | None:
    """The race ahead: how long is left, and the phases still to run."""
    race = results.get('race')
    if race is None:
        return None
    today = _today(results)
    days = (race.date - today).days
    weeks = results.get('race_block') or []
    phases: list[dict] = []
    for week in weeks:
        if not phases or phases[-1]['phase'] != week.phase:
            phases.append({'phase': week.phase, 'weeks': 0})
        phases[-1]['weeks'] += 1
    for entry in phases:
        n = entry['weeks']
        entry['label'] = _PHASE_LABELS[entry['phase']]
        entry['weeks_label'] = f'{n} week{"" if n == 1 else "s"}'
    if phases:
        terms.ref('training_phase')
    return {
        'label': race.label[0].upper() + race.label[1:],
        'date': race.date.isoformat(),
        'date_label': f'{race.date:%a} {_day_label(race.date)} {race.date.year}',
        'days': days,
        'days_label': 'Today' if days == 0 else str(days),
        'days_unit': '' if days == 0 else 'day to go' if days == 1 else 'days to go',
        'phases': phases,
    }


# --- runs ---------------------------------------------------------------------


_METRICS = (
    ('gap_pace_s_per_km', 'gap', 'pace'),
    ('perf_index', 'perf_index', 2),
    ('ef', 'ef', 3),
    ('decoupling_pct', 'decoupling', 'pct'),
    ('hr_drift_pct', 'hr_drift', 'pct'),
    ('trimp', 'trimp', 0),
)


def _metric(row, column: str, key: str, how, terms: _Terms) -> dict | None:
    value = _num(row.get(column))
    if value is None:
        return None
    if how == 'pace':
        label = fmt.fmt_pace(value)
    elif how == 'pct':
        label = fmt.fmt_pct(value, 1)
    else:
        label = fmt.fmt_num(value, how)
    t = glossary.term(terms.ref(key))
    return {
        'term': key,
        'name': t.name if t else key,
        'value': round(value, 4),
        'label': label,
    }


def _zone_list(row) -> list[float | None]:
    return [_round(row.get(f'z{i}_s'), 0) for i in range(1, 6)]


def _shares(row) -> dict | None:
    parts = {k: _num(row.get(f'{k}_s')) or 0.0 for k in ('easy', 'moderate', 'hard')}
    total = sum(parts.values())
    if total <= 0:
        return None
    return {k: round(v / total, 3) for k, v in parts.items()}


def _run_entry(row, read, terms: _Terms) -> dict:
    start = pd.Timestamp(row.get('start_time_local'))
    metrics = [_metric(row, *spec, terms) for spec in _METRICS]
    form = None
    if read is not None and read.form_direction is not None:
        form = {
            'direction': read.form_direction,
            'delta_pct': _round(read.form_delta_pct, 1),
            'label': fmt.fmt_signed(read.form_delta_pct, 0, '%'),
        }
    hr = _num(row.get('avg_hr'))
    return {
        'activity_id': str(row.get('activity_id')),
        'date': _date(start),
        'weekday': start.strftime('%a') if not pd.isna(start) else None,
        'date_label': f'{start:%a} {_day_label(start)}'
        if not pd.isna(start)
        else fmt.MISSING,
        'month_label': f'{start:%B %Y}' if not pd.isna(start) else fmt.MISSING,
        'time': start.strftime('%H:%M') if not pd.isna(start) else None,
        'name': row.get('activity_name')
        if isinstance(row.get('activity_name'), str)
        else None,
        'session': read.session if read else None,
        'tier': read.tier if read else NEUTRAL,
        'verdict': read.verdict if read else None,
        'summary': read.summary if read else None,
        'advice': read.advice if read else None,
        'detail': read.detail if read else None,
        'form': form,
        'distance': _km((_num(row.get('distance_m')) or 0.0) / 1000.0),
        'duration': _duration(row.get('duration_s')),
        'pace': _pace(row.get('avg_pace_s_per_km')),
        'avg_hr': {'bpm': round(hr), 'label': f'{hr:.0f} bpm'} if hr else None,
        'zones_s': _zone_list(row),
        'shares': _shares(row),
        'metrics': [m for m in metrics if m is not None],
    }


def _runs(results: dict, cfg: AnalysisConfig, terms: _Terms) -> tuple[list, list]:
    detail = results['detail']
    if detail is None or detail.empty:
        return [], []
    reads = {r.activity_id: r for r in results.get('readouts') or []}
    traces = results.get('traces') or {}
    entries = [
        _run_entry(row, reads.get(str(row.get('activity_id'))), terms)
        for _, row in detail.iterrows()
    ]
    entries.reverse()  # newest first
    recent = []
    for entry in entries[: cfg.report_recent_runs]:
        full = dict(entry)
        full['trace'] = traces.get(entry['activity_id']) or {
            't_s': [],
            'dist_m': [],
            'pace_s_per_km': [],
            'pace_smooth': [],
            'hr': [],
        }
        recent.append(full)
    return recent, entries


# --- trends -------------------------------------------------------------------


def _weekly(detail: pd.DataFrame) -> list[dict]:
    if detail is None or detail.empty:
        return []
    df = detail.copy()
    df['week'] = _run_times(df).dt.to_period('W').dt.start_time
    out = []
    for week, group in df.groupby('week'):
        km = {'easy': 0.0, 'moderate': 0.0, 'hard': 0.0, 'unknown': 0.0}
        for _, row in group.iterrows():
            dist = (_num(row.get('distance_m')) or 0.0) / 1000.0
            shares = _shares(row)
            if shares is None:
                km['unknown'] += dist
            else:
                for key, share in shares.items():
                    km[key] += dist * share
        total = sum(km.values())
        out.append(
            {
                'week': _date(week),
                'week_label': _date_label(week),
                'runs': int(len(group)),
                'km': round(total, 2),
                'label': f'{total:.1f} km',
                'easy_km': round(km['easy'], 2),
                'moderate_km': round(km['moderate'], 2),
                'hard_km': round(km['hard'], 2),
                'unknown_km': round(km['unknown'], 2),
            }
        )
    return out


def _fitness(results: dict, terms: _Terms) -> list[dict]:
    trend = (results.get('progression') or {}).get('perf_trend')
    if trend is None or trend.empty:
        return []
    terms.ref('perf_index')
    return [
        {
            'date': _date(row['start_time_local']),
            'date_label': _date_label(row['start_time_local']),
            'value': _round(row.get('perf_index'), 4),
            'rolling': _round(row.get('perf_index_roll'), 4),
            'activity_id': str(row.get('activity_id')),
        }
        for _, row in trend.iterrows()
    ]


def _frame_tier(frame) -> tuple[str | None, str | None]:
    if frame is None:
        return None, None
    return frame.attrs.get('confidence'), frame.attrs.get('caveat')


def _load(results: dict, cfg: AnalysisConfig, terms: _Terms) -> dict | None:
    acwr = (results.get('training_load') or {}).get('acwr')
    if acwr is None or acwr.empty:
        return None
    terms.ref('acwr')
    tier, caveat = _frame_tier(acwr)
    return {
        'tier': tier or 'exploratory',
        'caveat': caveat,
        'band': [cfg.acwr_sweet_low, cfg.acwr_sweet_high],
        'rows': [
            {
                'date': _date(row['date']),
                'date_label': _date_label(row['date']),
                'acute': _round(row.get('acute'), 1),
                'chronic': _round(row.get('chronic'), 1),
                'ratio': _round(row.get('acwr'), 2),
            }
            for _, row in acwr.iterrows()
        ],
    }


def _form(results: dict, terms: _Terms) -> dict | None:
    ff = (results.get('training_load') or {}).get('fitness_fatigue')
    if ff is None or ff.empty:
        return None
    for key in ('fitness', 'fatigue', 'form'):
        terms.ref(key)
    tier, caveat = _frame_tier(ff)
    return {
        'tier': tier or 'descriptive',
        'caveat': caveat,
        'rows': [
            {
                'date': _date(row['date']),
                'date_label': _date_label(row['date']),
                'fitness': _round(row.get('fitness'), 1),
                'fatigue': _round(row.get('fatigue'), 1),
                'form': _round(row.get('performance'), 1),
            }
            for _, row in ff.iterrows()
        ],
    }


def _recovery(results: dict, terms: _Terms) -> list[dict]:
    """Each night with its seven-day mean and the normal range around it."""
    reading = results.get('recovery')
    if reading is None:
        return []
    terms.ref('hr_rest')
    digits = {'resting_hr': 1, 'hrv_ms': 1, 'sleep_h': 2}
    out = []
    for day, row in reading.daily.iterrows():
        entry = {'date': _date(day), 'date_label': _date_label(day)}
        for key, places in digits.items():
            entry[key] = _round(row.get(key), places)
            for part in ('avg', 'lo', 'hi'):
                entry[f'{key}_{part}'] = _round(row.get(f'{key}_{part}'), places)
        out.append(entry)
    return out


_SIGNAL_WORDS = {
    'resting_hr': ('Resting heart rate', '{:.0f} bpm', 'lower is better'),
    'hrv_ms': ('Heart-rate variability', '{:.0f} ms', 'higher is better'),
    'sleep_h': ('Sleep', '{:.1f} h', 'more is better'),
}

_RECOVERY_WORDS = {
    recovery_mod.SETTLED: ('Yes, you are recovering', 'Carry on with the plan.'),
    recovery_mod.STRAINED: (
        'Not fully',
        'Keep the next run easy, or rest, until it settles.',
    ),
    recovery_mod.SHORT_SLEEP: (
        'Mostly, but you are short on sleep',
        'An earlier night will help more than another run.',
    ),
    recovery_mod.UNKNOWN: (
        'Too early to say',
        'Wear the watch overnight for two weeks and this starts to answer.',
    ),
}


def _signal_text(signal) -> str:
    _, how, _ = _SIGNAL_WORDS[signal.key]
    if signal.ok is None:
        return 'Not enough nights yet to compare.'
    # one decimal where whole numbers would print two sides of a line as equal
    value, limit = how.format(signal.value), how.format(signal.limit)
    if value == limit:
        fine = how.replace('.0f', '.1f')
        value, limit = fine.format(signal.value), fine.format(signal.limit)
    if signal.key == 'resting_hr':
        return (
            f'{value} this week, {"under" if signal.ok else "at or over"} '
            f'your {limit} line.'
        )
    return (
        f'{value} this week, {"at or over" if signal.ok else "under"} '
        f'{"your" if signal.key == "hrv_ms" else "the"} {limit} line.'
    )


def _recovery_reading(results: dict, cfg: AnalysisConfig) -> dict | None:
    """The answer to "are you recovering?", and the three lines behind it."""
    reading = results.get('recovery')
    if reading is None:
        return None
    title, action = _RECOVERY_WORDS[reading.state]
    return {
        'state': reading.state,
        'tier': reading.tier,
        'title': title,
        'action': action,
        'signals': [
            {
                'key': s.key,
                'label': _SIGNAL_WORDS[s.key][0],
                'better': _SIGNAL_WORDS[s.key][2],
                'tier': NEUTRAL if s.ok is None else GOOD if s.ok else WARNING,
                'text': _signal_text(s),
            }
            for s in reading.signals
        ],
        'source': (
            f'Lines: resting heart rate {cfg.rhr_elevated_bpm:.0f} bpm over your '
            'four-week average; HRV half '
            'a standard deviation below yours (Plews 2013, Vesterinen 2016); sleep '
            'seven hours (Watson 2015).'
        ),
    }


def _zones(results: dict, recent: list[dict], terms: _Terms) -> dict:
    athlete = results.get('athlete') or {}
    pace_names = {
        'E': 'Easy',
        'M': 'Marathon',
        'T': 'Threshold',
        'I': 'Interval',
        'R': 'Repetition',
    }
    pace = []
    for zone, band in (athlete.get('pace_zones') or {}).items():
        entry = _band(band)
        if entry is not None:
            beats = _num((athlete.get('usual_hr') or {}).get(zone))
            pace.append(
                {
                    'zone': zone,
                    'name': pace_names.get(zone, zone),
                    **entry,
                    'usual_hr': {
                        'bpm': _round(beats, 0),
                        'label': fmt.MISSING if beats is None else f'{beats:.0f} bpm',
                    },
                    'hr_target': _hr_target(zone, athlete.get('hr_zones') or {}),
                }
            )
    hr = []
    for zone, (lo, hi) in (athlete.get('hr_zones') or {}).items():
        lo_n, hi_n = _num(lo), _num(hi)
        if lo_n is None or hi_n is None:
            continue
        hr.append(
            {
                'zone': zone,
                'lo': round(lo_n),
                'hi': round(hi_n),
                'label': f'{lo_n:.0f}–{hi_n:.0f} bpm',
            }
        )
    if pace:
        terms.ref('pace_zones')
    if hr:
        terms.ref('hr_reserve')
    dots = [
        {
            'activity_id': r['activity_id'],
            'date': r['date'],
            'date_label': r['date_label'],
            'session': r['session'],
            'tier': r['tier'],
            'pace': r['pace'],
        }
        for r in recent
        if r['pace'] is not None
    ]
    return {
        'pace': pace,
        'hr': hr,
        'runs': dots,
        'source': _zone_source(athlete) if hr else None,
        'easy_source': _easy_source(athlete) if pace else None,
    }


#: The heart-rate zones each pace zone is run in. Repetitions are over before
#: heart rate catches up, so they have none.
_PACE_TO_HR = {'E': ('Z1', 'Z2'), 'M': ('Z3',), 'T': ('Z4',), 'I': ('Z5',)}


def _hr_target(zone: str, hr_zones: dict) -> dict:
    """The heart rate that goes with a pace zone, in zones and in bpm."""
    names = [name for name in _PACE_TO_HR.get(zone, ()) if name in hr_zones]
    if not names:
        return {'zones': None, 'label': fmt.MISSING}
    label = f'{hr_zones[names[0]][0]:.0f}–{hr_zones[names[-1]][1]:.0f} bpm'
    return {'zones': '–'.join(names), 'label': label}


def _zone_source(athlete: dict) -> str:
    """Where the heart-rate zones come from, in one sentence."""
    threshold = _num(athlete.get('hr_threshold'))
    if threshold is not None:
        return f'Cut from your threshold heart rate of {threshold:.0f} bpm.'
    hr_max, hr_rest = _num(athlete.get('hr_max')), _num(athlete.get('hr_rest'))
    if hr_max is None or hr_rest is None:
        return 'Estimated.'
    return (
        f'Estimated from your max of {hr_max:.0f} and resting {hr_rest:.0f} bpm. '
        'A tested threshold heart rate, added in Settings, is more exact.'
    )


def _easy_source(athlete: dict) -> str:
    """Where the easy pace comes from, in one sentence."""
    if athlete.get('easy_measured'):
        return 'Easy pace is checked against your own heart rate on recent runs.'
    return 'Easy pace comes from fitness alone: too few recent steady runs to check it.'


# --- where you stand ----------------------------------------------------------


def _stand(results: dict, cfg: AnalysisConfig, terms: _Terms) -> list[dict]:
    headline = results.get('headline') or {}
    chips = []

    delta = _num(headline.get('perf_index_delta_pct'))
    if delta is None:
        chips.append(
            _chip(
                'fitness',
                'Fitness',
                'unknown',
                'too early',
                NEUTRAL,
                'Not enough scored runs yet to tell which way it is moving.',
                'fitness',
                'observed',
            )
        )
    else:
        trend = 'up' if delta >= 2 else 'down' if delta <= -2 else 'flat'
        words = {'up': 'rising', 'down': 'slipping', 'flat': 'steady'}[trend]
        tier = {'up': GOOD, 'down': WARNING, 'flat': NEUTRAL}[trend]
        chips.append(
            _chip(
                'fitness',
                'Fitness',
                trend,
                words,
                tier,
                f'Your fitness score is {fmt.fmt_signed(delta, 0, "%")} on the '
                f'{cfg.trend_window_runs} runs before.',
                'fitness',
                'observed',
            )
        )
    terms.ref('perf_index')

    ratio = _num(headline.get('acwr'))
    if ratio is None:
        chips.append(
            _chip(
                'load',
                'Training load',
                'unknown',
                'not measured',
                NEUTRAL,
                'Training load needs heart rate on your runs to measure.',
                'load',
                'exploratory',
            )
        )
    else:
        if ratio > cfg.acwr_sweet_high:
            trend, words, tier = 'up', 'high', WARNING
            text = f'Your load is {ratio:.1f}× your usual — climbing fast.'
        elif ratio < cfg.acwr_sweet_low:
            trend, words, tier = 'down', 'low', NEUTRAL
            text = f'Your load is {ratio:.1f}× your usual — lighter than normal.'
        else:
            trend, words, tier = 'flat', 'steady', GOOD
            text = f'Your load is {ratio:.1f}× your usual — a safe range.'
        chips.append(
            _chip(
                'load', 'Training load', trend, words, tier, text, 'load', 'exploratory'
            )
        )
    terms.ref('acwr')

    chips.append(_recovery_chip(results))

    share = _num(headline.get('easy_share'))
    target = cfg.easy_share_target
    if share is None:
        chips.append(
            _chip(
                'easy_share',
                'Easy share',
                'unknown',
                'not measured',
                NEUTRAL,
                'Easy share needs heart rate on your runs to measure.',
                'weekly',
                'observed',
            )
        )
    else:
        on = share >= target - 0.02
        chips.append(
            _chip(
                'easy_share',
                'Easy share',
                'flat' if on else 'down',
                'on target' if on else 'too little',
                GOOD if on else WARNING,
                f'{share * 100:.0f}% of your recent running was easy; aim for '
                f'{target * 100:.0f}%.',
                'weekly',
                'observed',
            )
        )
    terms.ref('easy_share')
    return chips


def _recovery_chip(results: dict) -> dict:
    """The same reading the Recovery chart draws, as one chip."""
    reading = results.get('recovery')
    if reading is None:
        trend, state, tier = 'unknown', 'no data', NEUTRAL
        text = 'No overnight data in the export to read recovery from.'
    else:
        state, tier = reading.state, reading.tier
        trend = {GOOD: 'flat', WARNING: 'down'}.get(tier, 'unknown')
        flagged = [s for s in reading.signals if s.ok is False]
        if state == recovery_mod.UNKNOWN:
            text = 'Not enough nights yet to read recovery.'
        elif flagged:
            text = f'{_SIGNAL_WORDS[flagged[0].key][0]}: {_signal_text(flagged[0])}'
        else:
            text = 'Your overnight numbers are all in their normal range.'
    return _chip(
        'recovery', 'Recovery', trend, state, tier, text, 'recovery', 'observed'
    )


def _chip(key, label, trend, state, tier, summary, chart, confidence) -> dict:
    return {
        'key': key,
        'label': label,
        'trend': trend,
        'state': state,
        'tier': tier,
        'summary': summary,
        'chart': chart,
        'confidence': confidence,
    }


# --- details ------------------------------------------------------------------


def _comparison(comp) -> dict:
    return {
        'metric': comp.metric,
        'label': comp.label,
        'unit': comp.unit,
        'value': _round(comp.value, 1),
        'value_label': fmt.fmt_num(comp.value, 1)
        + (f' {comp.unit}' if comp.unit else ''),
        'percentile': _round(comp.percentile, 0),
        'percentile_label': fmt.fmt_ordinal(comp.percentile),
        'favourable_percentile': _round(comp.favourable_percentile, 0),
        'extrapolated': comp.extrapolated,
        'better': comp.norm.better,
        'direction_phrase': glossary.direction_phrase(comp.norm.better),
        'summary': comp.summary,
        'verdict': norms.placement_verdict(comp),
        'cohort': comp.norm.cohort,
        'caveat': comp.norm.caveat,
        'source': comp.norm.source,
        'modelled': comp.norm.modelled,
        'percentiles': {str(k): v for k, v in comp.norm.percentiles.items()},
    }


def _factors(result) -> dict | None:
    if result is None:
        return None
    imp = result.importances
    rows = []
    if imp is not None and not imp.empty:
        for _, row in imp.sort_values('perm_importance', ascending=False).iterrows():
            rows.append(
                {
                    'feature': str(row.get('feature')),
                    'coef': _round(row.get('coef'), 4),
                    'importance': _round(row.get('perm_importance'), 4),
                }
            )
    return {
        'tier': 'exploratory',
        'caveat': result.caveat,
        'cv_r2_mean': _round(result.cv_r2_mean, 3),
        'cv_r2_std': _round(result.cv_r2_std, 3),
        'dropped_collinear': list(result.dropped_collinear),
        'rows': rows,
    }


def _best_efforts(results: dict) -> list[dict]:
    frame = results.get('best_efforts')
    if frame is None or frame.empty:
        return []
    return [
        {
            'distance': _km((_num(row.get('distance_bucket_m')) or 0) / 1000.0, 1),
            'date': _date(row.get('start_time_local')),
            'date_label': _date_label(row.get('start_time_local')),
            'duration': _duration(row.get('duration_s')),
            'pace': _pace(row.get('pace_s_per_km')),
            'activity_id': str(row.get('activity_id')),
        }
        for _, row in frame.iterrows()
    ]


def _details(results: dict, terms: _Terms) -> dict:
    athlete = results.get('athlete') or {}
    for key in ('vdot', 'hr_max', 'hr_rest', 'percentile', 'critical_speed'):
        terms.ref(key)
    cs = results.get('cs_fit')
    return {
        'insights': [
            {
                'key': i.key,
                'title': i.title,
                'summary': i.summary,
                'detail': i.detail,
                'action': i.action,
                'tier': i.tier,
                'confidence': i.confidence,
            }
            for i in results.get('insights') or []
        ],
        'comparisons': [_comparison(c) for c in results.get('benchmarks') or []],
        'factors': _factors(results.get('factors')),
        'runner_type': {
            'text': results.get('runner_type'),
            'cs_mps': _round(getattr(cs, 'cs', None), 3),
            'cs_pace': _pace(1000.0 / cs.cs) if cs is not None and cs.cs else None,
            'd_prime_m': _round(getattr(cs, 'd_prime', None), 0),
            'confidence': getattr(cs, 'confidence', None),
            'efforts': getattr(cs, 'n_efforts', None),
        },
        'best_efforts': _best_efforts(results),
        'form': _form(results, terms),
        'athlete': {
            'hr_max': _round(athlete.get('hr_max'), 0),
            'hr_rest': _round(athlete.get('hr_rest'), 0),
            'hr_threshold': _round(athlete.get('hr_threshold'), 0),
            'vdot': _round(athlete.get('vdot'), 1),
            'training_vdot': _round(athlete.get('training_vdot'), 1),
        },
    }


def _caveats(results: dict) -> list[str]:
    out = list(results.get('caveats') or [])
    for frame in (results.get('training_load') or {}).values():
        caveat = getattr(frame, 'attrs', {}).get('caveat')
        if caveat and caveat not in out:
            out.append(caveat)
    factors = results.get('factors')
    if factors is not None and factors.caveat and factors.caveat not in out:
        out.append(factors.caveat)
    return out


# --- progress -----------------------------------------------------------------

_CONDITION_NAMES = {
    'log_elapsed': 'Time into the run',
    'km_before': 'Distance already run',
    'rhr_dev': 'Morning resting heart rate',
    'hrv_dev': 'Overnight heart-rate variability',
    'sleep_dev': 'Sleep the night before',
    'stress_dev': 'Stress the day before',
    'temp_c': 'Temperature (watch sensor)',
    'days_since': 'Days since your last run',
    'freshness': 'A bigger week than usual',
}

# How each kept condition's effect is read: a step in its own units, and the
# words for that step. ``log_elapsed`` is a doubling of time into the run.
_CONDITION_STEPS = {
    'log_elapsed': (math.log(2.0), 'from 20 to 40 minutes in'),
    'km_before': (5.0, 'per 5 km already run'),
    'rhr_dev': (5.0, 'when resting heart rate is 5 bpm above your usual'),
    'hrv_dev': (10.0, 'when heart-rate variability is 10 ms above your usual'),
    'sleep_dev': (1.0, 'per extra hour of sleep'),
    'stress_dev': (10.0, 'per 10 points of stress above your usual'),
    'temp_c': (1.0, 'per °C warmer'),
    'days_since': (1.0, 'per extra day since your last run'),
    'freshness': (10.0, 'in a week 10 km bigger than usual'),
}

# What the reference sentence calls each condition's usual value.
_CONDITION_USUAL = {
    'km_before': 'distance already run',
    'rhr_dev': 'resting heart rate',
    'hrv_dev': 'heart-rate variability',
    'sleep_dev': 'sleep',
    'stress_dev': 'stress',
    'temp_c': 'temperature',
    'days_since': 'rest between runs',
    'freshness': 'weekly distance',
}

_BEST_NAMES = {
    1000.0: '1 km',
    5000.0: '5 km',
    10000.0: '10 km',
    21097.5: 'Half marathon',
}

_FORM = {
    'cadence_spm': ('Cadence', 'cadence', 'steps/min', 0, 1.0),
    'stride_cm': ('Stride length', 'stride_length', 'cm', 0, 1.0),
    'gct_ms': ('Ground contact', 'ground_contact', 'ms', 0, 1.0),
    # named _mm by the export, but Garmin reports it in centimetres (~8-9)
    'vo_mm': ('Vertical oscillation', 'vertical_oscillation', 'cm', 1, 1.0),
}

# name, term, unit, digits, direction
_OTHERS = {
    'weekly_km': ('Weekly distance', 'training_volume', ' km', 1, 'neither'),
    'runs_per_week': ('Runs per week', 'training_volume', '', 1, 'neither'),
    'longest_km': ('Longest run', 'training_volume', ' km', 1, 'neither'),
    'long_run_decoupling': (
        'Heart-rate drift on long runs',
        'decoupling',
        '%',
        1,
        'lower',
    ),
    'perf_index': ('Fitness score', 'perf_index', '', 2, 'higher'),
    'garmin_vo2max': ('Garmin VO2max', 'garmin_vo2max', '', 0, 'higher'),
}


def _window_name(window) -> str:
    return 'the last 8 weeks' if window.months == 0 else f'{window.months} months ago'


def _range_label(window) -> str:
    start, end = window.start, window.end
    head = f'{start.day} {start:%b}' + (
        '' if start.year == end.year else f' {start.year}'
    )
    return f'{head} – {end.day} {end:%b} {end.year}'


def _bpm(value) -> str:
    return fmt.MISSING if _num(value) is None else f'{round(value):.0f} bpm'


def _signed_bpm(value) -> str:
    return fmt.fmt_signed(value, 1, ' bpm')


def _heart_summary(change, then_name: str) -> tuple[str, str]:
    """Tier and sentence for one lookback's heart-rate change."""
    if change is None:
        return (
            NEUTRAL,
            f'No pace was run often enough both now and {then_name} to compare.',
        )
    size = abs(change['value'])
    if change['hi'] < 0:
        return (
            GOOD,
            f'At the same paces your heart rate is {size:.0f} bpm lower '
            f'than {then_name}.',
        )
    if change['lo'] > 0:
        return (
            WARNING,
            f'At the same paces your heart rate is {size:.0f} bpm higher '
            f'than {then_name}.',
        )
    return (
        NEUTRAL,
        f'No clear change in your heart rate at the same paces since {then_name}.',
    )


def _condition(cond) -> dict:
    out = {
        'key': cond.key,
        'name': _CONDITION_NAMES[cond.key],
        'verdict': cond.verdict,
        'effect_bpm': None,
        'effect_label': None,
    }
    if cond.verdict == 'kept':
        step, words = _CONDITION_STEPS[cond.key]
        effect = cond.beta * step
        out['effect_bpm'] = _round(effect, 1)
        out['effect_label'] = f'{fmt.fmt_signed(effect, 1, " bpm")} {words}'
        out['text'] = 'Adjusted for.'
    elif cond.verdict == 'no effect':
        out['text'] = 'Tested: no measurable effect on your runs.'
    else:
        out['text'] = 'Not enough data to test.'
    return out


def _reference_sentence(model) -> str:
    kept = {c.key: c for c in model.kept()}
    if not kept:
        return (
            'Nothing measurably moved your heart rate beyond pace, so minutes '
            'are compared as run.'
        )
    bits = []
    if 'log_elapsed' in kept:
        minutes = math.exp(kept['log_elapsed'].median)
        bits.append(f'{minutes:.0f} minutes into a run')
    usual = [_CONDITION_USUAL[k] for k in kept if k in _CONDITION_USUAL]
    if usual:
        joined = (
            usual[0] if len(usual) == 1 else ', '.join(usual[:-1]) + ' and ' + usual[-1]
        )
        bits.append(f'on a day with your usual {joined}')
    return 'Every minute is compared as if run ' + ', '.join(bits) + '.'


def _band_rows(bands, windows, cfg, label_fn) -> list[dict]:
    rows = []
    for band in bands:
        lo = band['band_s']
        per = {}
        for w in windows:
            cell = band['windows'].get(w.key)
            per[w.key] = (
                None
                if cell is None
                else {
                    'value': _round(cell['value'], 2),
                    'lo': _round(cell['lo'], 2),
                    'hi': _round(cell['hi'], 2),
                    'label': label_fn(cell['value']),
                    'minutes': cell['minutes'],
                    'runs': cell['runs'],
                }
            )
        rows.append(
            {
                'band_s': lo,
                'centre_s': lo + cfg.progress_band_s / 2.0,
                'label': fmt.fmt_pace_range(lo, lo + cfg.progress_band_s),
                'windows': per,
            }
        )
    return rows


def _progress_heart(prog, cfg, terms) -> dict:
    terms.ref('hr_at_pace')
    caveat = (
        'Steady, flat minutes after the first ten of each run. Ranges are where '
        'the figure lands 9 times in 10 when whole runs are resampled. '
        'Temperature is the watch’s own sensor, warmed by your wrist; the export '
        'has no air temperature or humidity.'
    )
    model = prog.model
    out = {
        'unavailable_reason': prog.heart_reason,
        'confidence': 'modelled',
        'caveat': caveat,
        'bands': [],
        'changes': {},
        'conditions': [_condition(c) for c in model.conditions] if model else [],
        'reference': _reference_sentence(model) if model else None,
        'fit_label': (
            f'Fitted on {model.n_minutes:,} steady minutes from {model.n_runs} runs. '
            f'Accounting for these cut the error on runs the fit had not seen from '
            f'{model.base_rmse_bpm:.1f} to {model.rmse_bpm:.1f} bpm.'
        )
        if model
        else None,
    }
    heart = prog.heart
    for w in prog.windows[1:]:
        change = heart['changes'].get(w.key) if heart else None
        tier, summary = _heart_summary(change, _window_name(w))
        out['changes'][w.key] = {
            'value': _round(change['value'], 1) if change else None,
            'lo': _round(change['lo'], 1) if change else None,
            'hi': _round(change['hi'], 1) if change else None,
            'label': _signed_bpm(change['value']) if change else fmt.MISSING,
            'range_label': (
                f'{_signed_bpm(change["lo"])} to {_signed_bpm(change["hi"])}'
                if change
                else fmt.MISSING
            ),
            'bands': change['bands'] if change else 0,
            'tier': tier,
            'summary': summary,
        }
    if heart:
        out['bands'] = _band_rows(heart['bands'], prog.windows, cfg, _bpm)
    return out


def _form_summary(changes: dict, then_name: str) -> str:
    cad = changes.get('cadence_spm')
    stride = changes.get('stride_cm')
    if cad is None:
        return f'Not enough matched paces to compare your form with {then_name}.'
    steps = cad['value']
    if abs(steps) < 1.0:
        return f'Your cadence at matched paces is about the same as {then_name}.'
    more = 'more' if steps > 0 else 'fewer'
    count = round(abs(steps))
    noun = 'step' if count == 1 else 'steps'
    text = f'At matched paces you take {count} {more} {noun} a minute than {then_name}'
    if stride is not None and abs(stride['value']) >= 0.5:
        longer = 'longer' if stride['value'] > 0 else 'shorter'
        text += f', so each stride is {abs(stride["value"]):.0f} cm {longer}'
    return text + '.'


def _progress_form(prog, cfg, terms) -> dict:
    out = {'metrics': [], 'changes': {}, 'speed_up': {}, 'unavailable_reason': None}
    form = prog.form or {}
    if not form:
        out['unavailable_reason'] = 'No cadence in the steady minutes of your runs.'
    for key, (name, term, unit, digits, scale) in _FORM.items():
        block = form.get(key)
        if block is None:
            continue
        terms.ref(term)

        def label(v, unit=unit, digits=digits, scale=scale):
            return fmt.MISSING if _num(v) is None else f'{v * scale:.{digits}f} {unit}'

        bands = _band_rows(block['bands'], prog.windows, cfg, label)
        for row in bands:
            for cell in row['windows'].values():
                if cell is not None and scale != 1.0:
                    for k in ('value', 'lo', 'hi'):
                        cell[k] = _round(cell[k] * scale, 2)
        changes = {}
        for w in prog.windows[1:]:
            c = block['changes'].get(w.key)
            changes[w.key] = (
                None
                if c is None
                else {
                    'value': _round(c['value'] * scale, 2),
                    'label': fmt.fmt_signed(
                        round(c['value'] * scale, digits) + 0.0, digits, f' {unit}'
                    ),
                }
            )
        out['metrics'].append(
            {
                'key': key,
                'name': name,
                'term': term,
                'unit': unit,
                'bands': bands,
                'changes': changes,
            }
        )
    for w in prog.windows[1:]:
        per = {}
        for key in ('cadence_spm', 'stride_cm'):
            block = form.get(key)
            c = block['changes'].get(w.key) if block else None
            per[key] = c
        out['changes'][w.key] = {
            'tier': NEUTRAL,
            'summary': _form_summary(per, _window_name(w)),
        }
    for w in prog.windows:
        share = prog.speed_up.get(w.key)
        out['speed_up'][w.key] = (
            None
            if share is None
            else {
                'value': _round(share, 2),
                'label': (
                    f'{share * 100:.0f}% from longer strides, '
                    f'{(1 - share) * 100:.0f}% from quicker steps'
                ),
            }
        )
    return out


def _progress_bests(prog, terms) -> dict:
    terms.ref('best_effort')
    rows = []
    for metres, per in prog.bests.items():
        cells = {}
        for w in prog.windows:
            best = per.get(w.key)
            cells[w.key] = (
                None
                if best is None
                else {
                    'time_s': _round(best['time_s'], 0),
                    'label': fmt.fmt_duration(best['time_s']),
                    'pace': _pace(best['time_s'] / (metres / 1000.0)),
                    'date': _date(best['start_time_local']),
                    'date_label': _date_label(best['start_time_local']),
                    'activity_id': best['activity_id'],
                    'maximal': best['maximal'],
                    'note': None
                    if best['maximal'] is not False
                    else 'not an all-out effort',
                }
            )
        now = cells.get('now')
        changes = {}
        for w in prog.windows[1:]:
            then = cells.get(w.key)
            if now is None or then is None:
                changes[w.key] = None
                continue
            diff = now['time_s'] - then['time_s']
            if diff < 0:
                tier, note = GOOD, 'faster'
            elif now['maximal'] is False:
                tier, note = NEUTRAL, 'slower, but nothing recent was all-out'
            elif diff > 0:
                tier, note = WARNING, 'slower'
            else:
                tier, note = NEUTRAL, 'the same'
            changes[w.key] = {
                'value': _round(diff, 0),
                'label': fmt.fmt_signed_duration(diff),
                'tier': tier,
                'note': note,
            }
        rows.append(
            {
                'key': str(int(metres)),
                'label': _BEST_NAMES.get(metres, f'{metres / 1000:g} km'),
                'windows': cells,
                'changes': changes,
            }
        )
    return {'rows': rows}


def _progress_others(prog, cfg, terms) -> dict:
    rows = []
    for key, (name, term, unit, digits, direction) in _OTHERS.items():
        terms.ref(term)
        per = prog.others.get(key, {})
        cells = {
            w.key: None
            if per.get(w.key) is None
            else {
                'value': _round(per[w.key], 3),
                'label': f'{per[w.key]:.{digits}f}{unit}',
            }
            for w in prog.windows
        }
        now = per.get('now')
        changes = {}
        for w in prog.windows[1:]:
            then = per.get(w.key)
            if now is None or then is None:
                changes[w.key] = None
                continue
            diff = now - then
            base = abs(then)
            small = (
                base == 0 or abs(diff) / base * 100.0 < cfg.progress_change_floor_pct
            )
            if small or direction == 'neither':
                tier = NEUTRAL
            elif (diff > 0) == (direction == 'higher'):
                tier = GOOD
            else:
                tier = WARNING
            # a percentage moves in points, not in percent of itself
            suffix = ' pts' if unit == '%' else unit
            changes[w.key] = {
                'value': _round(diff, 3),
                'label': 'about the same'
                if small
                else fmt.fmt_signed(diff, digits, suffix),
                'tier': tier,
            }
        rows.append(
            {
                'key': key,
                'name': name,
                'term': term,
                'windows': cells,
                'changes': changes,
            }
        )
    return {'rows': rows}


def _progress(results: dict, cfg: AnalysisConfig, terms: _Terms) -> dict | None:
    prog = results.get('progress')
    if prog is None:
        return None
    return {
        'windows': [
            {
                'key': w.key,
                'name': _window_name(w),
                'label': 'Last 8 weeks' if w.months == 0 else f'{w.months} months ago',
                'range_label': _range_label(w),
                'runs': prog.runs.get(w.key, 0),
            }
            for w in prog.windows
        ],
        'default': prog.windows[1].key if len(prog.windows) > 1 else None,
        'heart': _progress_heart(prog, cfg, terms),
        'form': _progress_form(prog, cfg, terms),
        'bests': _progress_bests(prog, terms),
        'others': _progress_others(prog, cfg, terms),
    }


def _today(results: dict) -> dt.date:
    today = results.get('today')
    if isinstance(today, dt.date):
        return today
    if isinstance(today, str):
        return dt.date.fromisoformat(today)
    return dt.date.today()


def build_dashboard(results: dict, cfg: AnalysisConfig = DEFAULTS) -> dict:
    """Turn the analysis results into the dashboard's view-model.

    Args:
        results: The mapping ``cli.run_analysis`` assembles: the run
            ``detail`` frame, ``readouts``, ``plan``, ``schedule``,
            ``insights``, ``training_load``, ``progression``, ``wellness``,
            ``traces`` and the rest.
        cfg: Analysis configuration.

    Returns:
        A JSON-safe mapping: ``week`` (the plan as a decision), ``recent_runs``
        (with traces), ``runs`` (every run), ``trends``, ``stand``,
        ``details``, ``glossary`` and ``caveats``.
    """
    terms = _Terms()
    detail = results.get('detail')
    recent, every = _runs(results, cfg, terms)
    times = (
        _run_times(detail).dropna() if detail is not None and not detail.empty else []
    )
    payload = {
        'schema_version': SCHEMA_VERSION,
        'kind': 'dashboard',
        'generated_at': results.get('generated_at')
        or dt.datetime.now().strftime('%Y-%m-%dT%H:%M'),
        'today': _today(results).isoformat(),
        'data_through': _date(times.max()) if len(times) else None,
        'summary': {
            'runs': int(results.get('n_runs') or 0),
            'scored': int(results.get('n_scored') or 0),
            'errors': int(results.get('errors') or 0),
        },
        'race': _countdown(results, terms),
        'race_inputs': results.get('race_inputs'),
        'week_inputs': results.get('week_inputs'),
        'break_inputs': results.get('break_inputs') or [],
        'week': _week(results, cfg, terms),
        'recent_runs': recent,
        'runs': every,
        'trends': {
            'weekly': _weekly(detail),
            'fitness': _fitness(results, terms),
            'load': _load(results, cfg, terms),
            'recovery': _recovery(results, terms),
            'recovery_reading': _recovery_reading(results, cfg),
            'zones': _zones(results, recent, terms),
        },
        'progress': _progress(results, cfg, terms),
        'stand': _stand(results, cfg, terms),
        'details': _details(results, terms),
        'caveats': _caveats(results),
    }
    payload['glossary'] = terms.payload()
    return to_json_safe(payload)


# --- the race -----------------------------------------------------------------

_GOAL_WORDS = {
    'likely': 'On track',
    'realistic': 'Within reach',
    'ambitious': 'A stretch',
    'unlikely': 'Out of reach',
}

_TRAJECTORY_WORDS = {
    'modelled': 'fitted to your own history',
    'trend': 'extrapolated from your recent trend',
    'insufficient': 'held flat — not enough history to project',
}


def _member(member) -> dict:
    return {
        'name': member.name,
        'family': member.family or member.name,
        'time': _duration(member.time_s),
        'sigma': _duration(member.sigma_s),
        'source': member.source,
        'unavailable_reason': member.unavailable_reason,
        'anchor': _duration(member.anchor_s),
        'extrapolation': _round(member.extrapolation, 2),
        'reach': (
            'fitted at this distance'
            if not member.anchor_s
            else f'from a {fmt.fmt_duration(member.anchor_s)} effort'
        ),
    }


def _waterfall(plan) -> list[dict]:
    """Calculator time → the athlete's own adjustments → the prediction.

    Each step is a signed number of seconds with the sentence that explains
    it. The first step is the Daniels member alone (what a VDOT calculator
    gives); the second is everything the other models and the athlete's own
    endurance curve moved it; then durability and readiness, as the derate
    priced them, and a capping step only when the cap bit.
    """
    prediction = plan.prediction
    if prediction is None:
        return []
    raw = (
        prediction.raw_time_s
        if prediction.raw_time_s is not None
        else (prediction.time_s)
    )
    daniels = next(
        (
            m
            for m in prediction.members
            if m.name.lower().startswith('daniels') and m.time_s is not None
        ),
        None,
    )
    calc = daniels.time_s if daniels is not None else raw
    steps = [
        {
            'key': 'calculator',
            'label': 'Calculator time',
            'value': _duration(calc),
            'delta_s': None,
            'sentence': 'What a VDOT calculator gives for your fitness: one number '
            'for every runner at it.',
        }
    ]
    endurance = plan.endurance
    ei_sentence = (
        endurance_mod.endurance_verdict(endurance, prediction.daniels_ei)
        if endurance is not None
        else 'No endurance profile could be fitted, so the other models carry it.'
    )
    steps.append(
        {
            'key': 'endurance_index',
            'label': 'Your endurance and the other models',
            'delta_s': round(raw - calc, 1),
            'delta_label': fmt.fmt_signed_duration(raw - calc),
            'sentence': ei_sentence,
        }
    )
    derate = prediction.derate
    if derate is not None:
        d_s = raw * derate.durability_pct / 100.0
        r_s = raw * derate.readiness_pct / 100.0
        steps.append(
            {
                'key': 'durability',
                'label': 'Durability',
                'delta_s': round(d_s, 1),
                'delta_label': fmt.fmt_signed_duration(d_s),
                'sentence': _durability_sentence(plan.durability, derate),
            }
        )
        steps.append(
            {
                'key': 'race_readiness',
                'label': 'Readiness',
                'delta_s': round(r_s, 1),
                'delta_label': fmt.fmt_signed_duration(r_s),
                'sentence': ' '.join(plan.readiness.shortfalls)
                if plan.readiness is not None and plan.readiness.shortfalls
                else 'The volume and long run behind the race support the distance.',
            }
        )
        rest = prediction.time_s - (raw + d_s + r_s)
        if derate.capped and abs(rest) >= 1.0:
            steps.append(
                {
                    'key': 'cap',
                    'label': 'Capped',
                    'delta_s': round(rest, 1),
                    'delta_label': fmt.fmt_signed_duration(rest),
                    'sentence': 'The total adjustment hit its cap.',
                }
            )
    steps.append(
        {
            'key': 'prediction',
            'label': 'Prediction',
            'value': _duration(prediction.time_s),
            'delta_s': None,
            'sentence': 'The time this report predicts, with its range.',
        }
    )
    return steps


def _durability_sentence(durability, derate) -> str:
    if durability is None or durability.confidence != 'measured':
        return (
            'Not enough long runs to measure how you hold up late in a race, so '
            'no adjustment was made.'
        )
    verdict = 'better' if durability.excess_pct < 0 else 'worse'
    return (
        f'Your long runs decouple at {durability.decoupling_pct:.1f}%, '
        f'{abs(durability.excess_pct):.1f} points {verdict} than the 5% that reads '
        f'as good — worth {derate.durability_pct:+.1f}% over this distance.'
    )


def _race_week(week, terms: _Terms) -> dict:
    end = week.week_start + dt.timedelta(days=6)
    return {
        'week_start': _date(week.week_start),
        'dates_label': f'{_day_label(week.week_start)} – {_date_label(end)}',
        'weeks_to_race': week.weeks_to_race,
        'phase': week.phase,
        'phase_label': _PHASE_LABELS.get(week.phase, week.phase),
        'volume': _km(week.volume_km, 0),
        'easy': _km(week.easy_km, 0),
        'quality': _km(week.quality_km, 0),
        'vdot': _round(week.vdot, 1),
        'mid': _duration(week.predicted_s),
        'lo': _duration(week.lo_s),
        'hi': _duration(week.hi_s),
        'inactive': week.inactive,
        'note': week.note,
        'sessions': [_session(s, terms) for s in week.sessions],
    }


def build_race_dashboard(bundle: dict, cfg: AnalysisConfig = DEFAULTS) -> dict:
    """Turn a race bundle into the Race tab's view-model.

    Args:
        bundle: ``race`` (a ``raceplan.RacePlan`` or ``None``), ``refusal``,
            ``generated_at``, ``caveats`` and ``inputs`` (the parameters the
            race was projected with).
        cfg: Analysis configuration.

    Returns:
        A JSON-safe mapping. ``refusal`` is set, and ``prediction`` is
        ``None``, when no projection could be made — none is guessed.
    """
    terms = _Terms()
    plan = bundle.get('race')
    payload = {
        'schema_version': SCHEMA_VERSION,
        'kind': 'race_dashboard',
        'generated_at': bundle.get('generated_at')
        or dt.datetime.now().strftime('%Y-%m-%dT%H:%M'),
        'inputs': bundle.get('inputs') or {},
        'break_inputs': bundle.get('break_inputs') or [],
        'refusal': bundle.get('refusal'),
        'caveats': list(bundle.get('caveats') or []),
        'prediction': None,
    }
    if plan is None:
        payload['glossary'] = terms.payload()
        return to_json_safe(payload)

    for key in (
        'race_prediction',
        'projection_band',
        'vdot_trajectory',
        'endurance_index',
        'durability',
        'race_readiness',
        'training_phase',
    ):
        terms.ref(key)
    prediction = plan.prediction
    payload['race'] = {
        'date': plan.race_date.isoformat(),
        'date_label': f'{plan.race_date:%a} {_date_label(plan.race_date)}',
        'distance_m': plan.distance_m,
        'label': plan.distance_label,
        'title': plan.distance_label[:1].upper() + plan.distance_label[1:],
        'weeks': len(plan.weeks),
    }
    payload['trajectory'] = {
        'tier': plan.confidence,
        'words': _TRAJECTORY_WORDS.get(plan.confidence, plan.confidence),
    }
    if prediction is not None:
        km = plan.distance_m / 1000.0
        payload['prediction'] = {
            'time': _duration(prediction.time_s),
            'lo': _duration(prediction.lo_s),
            'hi': _duration(prediction.hi_s),
            'interval_pct': _round(prediction.interval_pct, 0),
            'pace': _pace(prediction.time_s / km),
            'tier': prediction.confidence,
            'trajectory_tier': plan.confidence,
            'caveat': prediction.caveat,
            'vdot': _round(prediction.vdot, 1),
            'raw_time': _duration(prediction.raw_time_s),
        }
        payload['members'] = [_member(m) for m in prediction.members]
        payload['waterfall'] = _waterfall(plan)
        payload['waterfall_disclaimer'] = (
            'The magnitudes are published; the coefficients turning them into a '
            "percentage of race pace are this app's own model, not a fitted one."
        )
    goal = plan.goal
    if goal is not None:
        terms.ref('goal_probability')
        payload['goal'] = {
            'time': _duration(goal.goal_s),
            'pace': _pace(goal.goal_pace_s_per_km),
            'probability': _round(goal.probability, 3),
            'probability_label': fmt.fmt_pct(goal.probability * 100.0),
            'verdict': goal.verdict,
            'words': _GOAL_WORDS.get(goal.verdict, goal.verdict),
            'tier': goal.tier,
            'achievable': _duration(goal.achievable_time_s),
            'achievable_date': goal.achievable_date,
            'required_gain_per_week': _round(goal.required_gain_per_week, 2),
            'max_plausible_gain_per_week': _round(goal.max_plausible_gain_per_week, 2),
            'gaps': list(goal.gaps),
            'suggestions': list(goal.suggestions),
        }
    payload['weeks'] = [_race_week(w, terms) for w in plan.weeks]
    payload['plan_caveats'] = list(plan.caveats)
    payload['caveats'] = payload['caveats'] + [
        c for c in plan.caveats if c not in payload['caveats']
    ]
    payload['glossary'] = terms.payload()
    return to_json_safe(payload)
