from garmin_export import auth


class FakeGarmin:
    instances = []

    def __init__(self, email=None, password=None, prompt_mfa=None):
        self.email = email
        self.password = password
        self.prompt_mfa = prompt_mfa
        self.resumed_from = None
        self.logged_in_with_token = None
        self.dumped_to = None
        FakeGarmin.instances.append(self)

    def login(self, tokenstore=None):
        # Simulate: resume attempt with a tokenstore that doesn't exist fails.
        if tokenstore is not None and self._token_missing:
            raise FileNotFoundError("no tokens")
        self.logged_in_with_token = tokenstore
        return True

    def garth_dump(self, path):
        self.dumped_to = path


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
    monkeypatch.setenv("GARMIN_EMAIL", "e@x.com")
    monkeypatch.setenv("GARMIN_PASSWORD", "pw")
    client = auth.get_client(
        token_dir=str(tmp_path),
        garmin_factory=_factory(token_missing=True),
        mfa_prompt=lambda _: "123456",
    )
    assert client.email == "e@x.com"
    assert client.password == "pw"
    assert client.dumped_to == str(tmp_path)


def test_missing_credentials_raises_runtimeerror(tmp_path, monkeypatch):
    import pytest
    FakeGarmin.instances.clear()
    monkeypatch.delenv("GARMIN_EMAIL", raising=False)
    monkeypatch.delenv("GARMIN_PASSWORD", raising=False)
    monkeypatch.setattr(auth, "load_dotenv", lambda *a, **k: None)
    with pytest.raises(RuntimeError):
        auth.get_client(
            token_dir=str(tmp_path),
            garmin_factory=_factory(token_missing=True),
            mfa_prompt=lambda _: "123456",
        )
