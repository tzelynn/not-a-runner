import math

from running_analysis import formatting as fmt


def test_fmt_pace_renders_min_per_km():
    assert fmt.fmt_pace(418.3) == '6:58/km'
    assert fmt.fmt_pace(418.3, unit=False) == '6:58'
    assert fmt.fmt_pace(60.0) == '1:00/km'


def test_fmt_pace_rounds_to_whole_seconds():
    assert fmt.fmt_pace(419.6) == '7:00/km'


def test_fmt_pace_missing_and_nonpositive():
    assert fmt.fmt_pace(None) == fmt.MISSING
    assert fmt.fmt_pace(float('nan')) == fmt.MISSING
    assert fmt.fmt_pace(0.0) == fmt.MISSING


def test_fmt_pace_range():
    assert fmt.fmt_pace_range(418.3, 524.6) == '6:58–8:45/km'
    assert fmt.fmt_pace_range(None, 524.6) == fmt.MISSING


def test_fmt_duration_switches_on_the_hour():
    assert fmt.fmt_duration(2673.0) == '44:33'
    assert fmt.fmt_duration(3600.0) == '1:00:00'
    assert fmt.fmt_duration(None) == fmt.MISSING


def test_fmt_km_and_num_and_pct():
    assert fmt.fmt_km(6017.87) == '6.02'
    assert fmt.fmt_num(34.638, 1) == '34.6'
    assert fmt.fmt_pct(12.34, 1) == '12.3%'
    assert fmt.fmt_signed(-5.4, 1, '%') == '-5.4%'


def test_a_change_that_rounds_to_zero_carries_no_sign():
    # 'Your fitness score is -0% on the 10 runs before.' read as a decline
    assert fmt.fmt_signed(-0.3, 0, '%') == '0%'
    assert fmt.fmt_signed(0.04, 1) == '0.0'
    assert fmt.fmt_signed(0.6, 0, '%') == '+1%'
    assert fmt.fmt_pct(-0.2) == '0%'


def test_fmt_planned_volume_prints_a_partial_week_rather_than_hiding_it():
    # A week entirely away has no distance to print; one only partly away has
    # kilometres that are the plan's own numbers.
    assert fmt.fmt_planned_volume(0.0, True, 'away') == 'away'
    assert fmt.fmt_planned_volume(32.4, True, 'away') == '32 (away)'
    assert fmt.fmt_planned_volume(54.0, False) == '54'
    assert fmt.fmt_planned_volume(None, True) == fmt.MISSING


def test_fmt_date_truncates_a_timestamp():
    assert fmt.fmt_date('2026-08-30 18:15:57') == '2026-08-30'
    assert fmt.fmt_date(None) == fmt.MISSING


def test_missing_is_a_single_placeholder_for_nan_and_none():
    assert fmt._is_missing(math.nan)
    assert fmt._is_missing(None)
    assert not fmt._is_missing(0.0)


def test_fmt_num_never_prints_negative_zero():
    assert fmt.fmt_num(-0.0001, 3) == '0.000'
    assert fmt.fmt_num(-0.0, 1) == '0.0'


def test_fmt_ordinal_uses_the_right_english_suffix():
    assert fmt.fmt_ordinal(1) == '1st'
    assert fmt.fmt_ordinal(2) == '2nd'
    assert fmt.fmt_ordinal(3) == '3rd'
    assert fmt.fmt_ordinal(4) == '4th'
    assert fmt.fmt_ordinal(11) == '11th'  # the teens are all 'th'
    assert fmt.fmt_ordinal(12) == '12th'
    assert fmt.fmt_ordinal(13) == '13th'
    assert fmt.fmt_ordinal(21) == '21st'
    assert fmt.fmt_ordinal(78.4) == '78th'
    assert fmt.fmt_ordinal(None) == fmt.MISSING


def test_fmt_inline_label_keeps_acronyms_but_lowers_sentences():
    assert fmt.fmt_inline_label('Max heart rate') == 'max heart rate'
    assert fmt.fmt_inline_label('VDOT') == 'VDOT'
    assert fmt.fmt_inline_label('TRIMP') == 'TRIMP'
    assert fmt.fmt_inline_label('') == ''


def test_signed_duration_reads_as_a_clock_not_as_seconds():
    assert fmt.fmt_signed_duration(893.2) == '+14:53'
    assert fmt.fmt_signed_duration(-294) == '-4:54'
    assert fmt.fmt_signed_duration(0.2) == '0:00'
    assert fmt.fmt_signed_duration(None) == fmt.MISSING
