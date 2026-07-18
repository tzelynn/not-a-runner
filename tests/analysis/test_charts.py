import pandas as pd

from running_analysis import charts


def test_save_line_chart_writes_png(tmp_path):
    s = pd.Series([1.0, 2.0, 3.0], index=pd.date_range("2026-01-01", periods=3))
    out = charts.save_line_chart({"perf": s}, "Progression", "index", tmp_path / "p.png")
    assert out.exists()
    assert out.stat().st_size > 0
