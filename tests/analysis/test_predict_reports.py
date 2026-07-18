from running_analysis import predict_reports, pacing
from running_analysis.race_models import RacePrediction


def _pred(dist, t, conf="moderate", caveats=()):
    return RacePrediction(dist, t, t * 0.98, t * 1.02, t / (dist / 1000.0),
                          {"vdot": t}, conf, caveats)


def test_label_for_standard_distances():
    assert predict_reports.label_for(5000.0) == "5K"
    assert predict_reports.label_for(42195.0) == "Marathon"
    assert predict_reports.label_for(3000.0) == "3.0K"


def test_render_current_race_table_has_rows():
    lines = predict_reports.render_current_race_table([_pred(5000.0, 1200.0)])
    text = "\n".join(lines)
    assert "5K" in text
    assert "Distance" in text  # header


def test_write_report_writes_md_and_csvs(tmp_path):
    results = {
        "current_races": [_pred(5000.0, 1200.0), _pred(42195.0, 12600.0,
                          caveats=("Marathon extrapolates ...",))],
        "splits": {"5K": pacing.optimized_splits(5000.0, 1200.0)},
    }
    path = predict_reports.write_prediction_report(results, tmp_path)
    assert path.name == "predictions.md"
    text = path.read_text()
    assert "## Current race predictions" in text
    assert "## Optimized splits — 5K" in text
    assert "## Caveats" in text and "Marathon" in text
    assert (tmp_path / "race_predictions.csv").exists()
    assert (tmp_path / "splits_5K.csv").exists()


def test_write_report_renders_projection_and_detrain(tmp_path):
    from running_analysis import scenarios
    from running_analysis.athlete import AthleteProfile
    from running_analysis.race_fitness import CurrentFitness
    fit = CurrentFitness(50.0, 0.1, 6, "moderate")
    prof = AthleteProfile(190.0, 50.0, None, {}, {})
    results = {
        "projection": scenarios.project_to_date(fit, "2026-07-18", "2026-09-01", 21097.5),
        "detrain": scenarios.detrain(50.0, 21, 10000.0, prof),
    }
    path = predict_reports.write_prediction_report(results, tmp_path)
    text = path.read_text()
    assert "## Projection" in text
    assert "## Effect of a 21-day break" in text
    assert "HR rise" in text


def test_write_report_handles_insufficient_note(tmp_path):
    path = predict_reports.write_prediction_report({"note": "insufficient data"}, tmp_path)
    text = path.read_text()
    assert "insufficient data" in text


def test_write_report_renders_fitness_confidence(tmp_path):
    results = {"fitness": {"vdot": 51.3, "confidence": "low", "n_efforts": 2}}
    text = predict_reports.write_prediction_report(results, tmp_path).read_text()
    assert "Current fitness: VDOT ~51.3" in text
    assert "confidence low" in text
