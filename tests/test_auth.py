from garmin_export import auth


class _FakeGarth:
    def __init__(self, owner):
        self._owner = owner

    def dump(self, path):
        self._owner.dumped_to = path


class FakeGarmin:
    instances = []

    def __init__(self, email=None, password=None, prompt_mfa=None):
        self.email = email
        self.password = password
        self.prompt_mfa = prompt_mfa
        self.logged_in_with_token = None
        self.dumped_to = None
        self.garth = _FakeGarth(self)
        FakeGarmin.instances.append(self)

    def login(self, tokenstore=None):
        # Simulate: resume attempt with a tokenstore that doesn't exist fails.
        if tokenstore is not None and self._token_missing:
            raise FileNotFoundError('no tokens')
        self.logged_in_with_token = tokenstore
        return True


def _factory(token_missing):
    def make(**kwargs):
        g = FakeGarmin(**kwargs)
        g._token_missing = token_missing
        return g

    return make


def test_resumes_from_existing_tokens(tmp_path, monkeypatch):
    FakeGarmin.instances.clear()
    client = auth.get_client(
        token_dir=str(tmp_path),
        garmin_factory=_factory(token_missing=False),
    )
    assert client.logged_in_with_token == str(tmp_path)
    assert client.dumped_to is None  # no fresh login needed


def test_fresh_login_when_no_tokens(tmp_path, monkeypatch):
    FakeGarmin.instances.clear()
    monkeypatch.setenv('GARMIN_EMAIL', 'e@x.com')
    monkeypatch.setenv('GARMIN_PASSWORD', 'pw')
    client = auth.get_client(
        token_dir=str(tmp_path),
        garmin_factory=_factory(token_missing=True),
        mfa_prompt=lambda _: '123456',
    )
    assert client.email == 'e@x.com'
    assert client.password == 'pw'
    assert client.dumped_to == str(tmp_path)


def test_given_credentials_win_over_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv('GARMIN_EMAIL', 'env@x.com')
    monkeypatch.setenv('GARMIN_PASSWORD', 'env-pw')
    client = auth.get_client(
        token_dir=str(tmp_path),
        garmin_factory=_factory(token_missing=True),
        email='e@x.com',
        password='pw',
    )
    assert (client.email, client.password) == ('e@x.com', 'pw')


def test_missing_credentials_raises_runtimeerror(tmp_path, monkeypatch):
    import pytest

    FakeGarmin.instances.clear()
    monkeypatch.delenv('GARMIN_EMAIL', raising=False)
    monkeypatch.delenv('GARMIN_PASSWORD', raising=False)
    monkeypatch.setattr(auth, 'load_dotenv', lambda *a, **k: None)
    with pytest.raises(RuntimeError):
        auth.get_client(
            token_dir=str(tmp_path),
            garmin_factory=_factory(token_missing=True),
            mfa_prompt=lambda _: '123456',
        )


def test_real_garmin_exposes_methods_auth_relies_on():
    # Guards against mock/real API drift: auth.get_client calls these.
    from garminconnect import Garmin

    g = Garmin()
    assert hasattr(g, 'login')
    assert hasattr(g, 'garth') and hasattr(g.garth, 'dump')


def test_the_token_directory_is_looked_up_when_called(tmp_path, monkeypatch):
    # Bound as a default argument it ignored every redirect, so an app test
    # resumed the developer's real Garmin session.
    used = []

    class Client:
        def login(self, tokenstore=None):
            used.append(tokenstore)

    monkeypatch.setattr(auth, 'TOKEN_DIR', str(tmp_path / 'elsewhere'))
    auth.get_client(garmin_factory=lambda **k: Client())
    assert used == [str(tmp_path / 'elsewhere')]


def test_the_password_is_only_asked_for_when_the_session_is_gone(tmp_path):
    asked = []

    class Client:
        def __init__(self, live, **kwargs):
            self.live, self.kwargs, self.garth = live, kwargs, self

        def login(self, tokenstore=None):
            if tokenstore and not self.live:
                raise FileNotFoundError('no tokens')

        def dump(self, path):
            pass

    def credentials():
        asked.append(1)
        return 'a@b.test', 'pw'

    def get(live):
        return auth.get_client(
            token_dir=str(tmp_path),
            garmin_factory=lambda **k: Client(live, **k),
            credentials=credentials,
        )

    get(True)
    assert not asked
    assert get(False).kwargs['password'] == 'pw'
    assert asked == [1]
