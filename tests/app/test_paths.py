import json

from runner_app import paths


def test_the_app_home_follows_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.APP_DIR_ENV, str(tmp_path / 'elsewhere'))
    assert paths.app_dir() == tmp_path / 'elsewhere'
    assert paths.settings_path().parent == tmp_path / 'elsewhere'
    assert paths.state_path().parent == tmp_path / 'elsewhere'


def test_settings_round_trip_through_a_real_file(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.APP_DIR_ENV, str(tmp_path / 'home'))
    saved = paths.save_settings(
        paths.Settings(data_dir=str(tmp_path / 'data'), age=31, sex='f')
    )
    assert saved.sex == 'F'
    assert json.loads(paths.settings_path().read_text())['age'] == 31
    assert paths.load_settings() == saved


def test_a_missing_settings_file_gives_usable_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.APP_DIR_ENV, str(tmp_path / 'home'))
    monkeypatch.chdir(tmp_path)
    settings = paths.load_settings()
    assert settings.age is None
    assert settings.sex == 'M'
    assert settings.data_dir == str(tmp_path / 'home' / 'data')


def test_an_existing_export_in_the_working_directory_is_adopted(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.APP_DIR_ENV, str(tmp_path / 'home'))
    checkout = tmp_path / 'checkout'
    (checkout / 'data').mkdir(parents=True)
    (checkout / 'data' / 'activities.csv').write_text('activity_id\n')
    monkeypatch.chdir(checkout)
    assert paths.load_settings().data_dir == str(checkout / 'data')


def test_corrupt_settings_degrade_rather_than_raise(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.APP_DIR_ENV, str(tmp_path / 'home'))
    monkeypatch.chdir(tmp_path)
    paths.app_dir().mkdir(parents=True)
    paths.settings_path().write_text('{not json at all')
    settings = paths.load_settings()
    assert settings.sex == 'M'


def test_unknown_keys_and_impossible_ages_are_dropped(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.APP_DIR_ENV, str(tmp_path / 'home'))
    monkeypatch.chdir(tmp_path)
    paths.app_dir().mkdir(parents=True)
    paths.settings_path().write_text(
        json.dumps({'data_dir': str(tmp_path), 'age': 400, 'sex': 'X', 'extra': 1})
    )
    settings = paths.load_settings()
    assert settings.age is None
    assert settings.sex == 'M'


def test_the_report_directory_sits_inside_the_data_directory(tmp_path):
    settings = paths.Settings(data_dir=str(tmp_path / 'data'))
    assert settings.out_path == tmp_path / 'data' / 'analysis'
