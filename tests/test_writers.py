import csv
import os

from garmin_export import writers


def _read(path):
    with open(path, newline='', encoding='utf-8') as fh:
        return list(csv.DictReader(fh))


def test_creates_file_with_declared_columns(tmp_path):
    p = str(tmp_path / 'out.csv')
    n = writers.append_rows(p, [{'id': '1', 'a': 'x'}], ['id', 'a', 'b'], 'id')
    assert n == 1
    rows = _read(p)
    assert rows[0] == {'id': '1', 'a': 'x', 'b': ''}


def test_missing_columns_blank_and_extra_dropped(tmp_path):
    p = str(tmp_path / 'out.csv')
    writers.append_rows(p, [{'id': '1', 'extra': 'z'}], ['id', 'a'], 'id')
    rows = _read(p)
    assert rows[0] == {'id': '1', 'a': ''}


def test_append_dedupes_keeping_last(tmp_path):
    p = str(tmp_path / 'out.csv')
    writers.append_rows(p, [{'id': '1', 'a': 'old'}], ['id', 'a'], 'id')
    writers.append_rows(
        p, [{'id': '1', 'a': 'new'}, {'id': '2', 'a': 'b'}], ['id', 'a'], 'id'
    )
    rows = {r['id']: r['a'] for r in _read(p)}
    assert rows == {'1': 'new', '2': 'b'}


def test_composite_key_dedupe(tmp_path):
    p = str(tmp_path / 'out.csv')
    cols = ['aid', 'idx', 'v']
    writers.append_rows(p, [{'aid': '1', 'idx': '0', 'v': 'a'}], cols, ('aid', 'idx'))
    writers.append_rows(
        p,
        [{'aid': '1', 'idx': '0', 'v': 'b'}, {'aid': '1', 'idx': '1', 'v': 'c'}],
        cols,
        ('aid', 'idx'),
    )
    rows = {(r['aid'], r['idx']): r['v'] for r in _read(p)}
    assert rows == {('1', '0'): 'b', ('1', '1'): 'c'}


def test_numeric_columns_not_float_coerced(tmp_path):
    # A batch where a numeric column has a value in one row and is missing/None
    # in another must NOT coerce ints to "123.0"-style floats.
    p = str(tmp_path / 'out.csv')
    rows = [
        {'id': 123, 'hr': 150},
        {'id': 456, 'hr': None},  # missing metric -> must stay blank, not NaN/float
    ]
    writers.append_rows(p, rows, ['id', 'hr'], 'id')
    got = {r['id']: r['hr'] for r in _read(p)}
    assert got == {'123': '150', '456': ''}


def test_rows_that_change_nothing_leave_the_file_alone(tmp_path):
    # the app reads the modification time as "there is something new here"
    path = tmp_path / 'w.csv'
    row = {'date': '2026-07-01', 'hr': 48, 'note': None}
    writers.append_rows(str(path), [row], ['date', 'hr', 'note'], 'date')
    os.utime(path, (1000, 1000))
    n = writers.append_rows(str(path), [row], ['date', 'hr', 'note'], 'date')
    assert n == 1
    assert path.stat().st_mtime == 1000

    changed = {**row, 'hr': 49}
    writers.append_rows(str(path), [changed], ['date', 'hr', 'note'], 'date')
    assert path.stat().st_mtime > 1000
    assert '49' in path.read_text()
