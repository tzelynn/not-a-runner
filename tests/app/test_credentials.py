import pytest

from runner_app import credentials


class FakeKeyring:
    """An in-memory stand-in with the two methods the module uses."""

    def __init__(self, fail_on_write=False):
        self.store = {}
        self.fail_on_write = fail_on_write

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        if self.fail_on_write:
            raise RuntimeError('the keychain is locked')
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.store:
            raise KeyError('no such entry')
        del self.store[(service, username)]


@pytest.fixture
def fake(monkeypatch):
    kr = FakeKeyring()
    monkeypatch.setattr(credentials, '_keyring', lambda: kr)
    return kr


def test_a_stored_pair_comes_back_from_the_keychain(fake):
    credentials.store('runner@example.com', 'hunter2')
    pair = credentials.load()
    assert pair.email == 'runner@example.com'
    assert pair.password == 'hunter2'
    assert pair.source == credentials.KEYCHAIN
    assert pair.complete


def test_the_password_is_never_stored_under_a_guessable_shared_key(fake):
    credentials.store('runner@example.com', 'hunter2')
    assert fake.store[(credentials.SERVICE, 'runner@example.com')] == 'hunter2'
    assert fake.store[(credentials.SERVICE, credentials.EMAIL_KEY)] == (
        'runner@example.com'
    )


def test_clearing_removes_both_entries(fake):
    credentials.store('runner@example.com', 'hunter2')
    assert credentials.clear() is True
    assert fake.store == {}
    assert credentials.load().source != credentials.KEYCHAIN


def test_clearing_nothing_is_not_an_error(fake):
    credentials.clear()
    assert fake.store == {}


def test_the_environment_is_the_fallback(monkeypatch):
    monkeypatch.setattr(credentials, '_keyring', lambda: None)
    monkeypatch.setenv('GARMIN_EMAIL', 'env@example.com')
    monkeypatch.setenv('GARMIN_PASSWORD', 'from-the-env')
    pair = credentials.load()
    assert pair.source == credentials.ENVIRONMENT
    assert pair.email == 'env@example.com'


def test_nothing_configured_reports_nothing(monkeypatch):
    import dotenv

    monkeypatch.setattr(credentials, '_keyring', lambda: None)
    # load_dotenv() searches upwards from this package's own file, so in a
    # checkout it finds the repository's .env whatever the cwd is.
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *a, **k: False)
    monkeypatch.delenv('GARMIN_EMAIL', raising=False)
    monkeypatch.delenv('GARMIN_PASSWORD', raising=False)
    pair = credentials.load()
    assert pair.source == credentials.NONE
    assert not pair.complete


def test_without_a_keychain_the_app_refuses_to_invent_a_store(monkeypatch):
    monkeypatch.setattr(credentials, '_keyring', lambda: None)
    with pytest.raises(RuntimeError, match='No OS keychain'):
        credentials.store('runner@example.com', 'hunter2')


def test_a_locked_keychain_is_reported_not_swallowed(monkeypatch):
    locked = FakeKeyring(fail_on_write=True)
    monkeypatch.setattr(credentials, '_keyring', lambda: locked)
    with pytest.raises(RuntimeError, match='refused the write'):
        credentials.store('runner@example.com', 'hunter2')


def test_the_status_never_reads_the_password_on_macos(monkeypatch):
    # Reading it is what raises the "confidential information" dialog, and the
    # page asks for the status every time it opens.
    backend = type('Keyring', (), {'__module__': 'keyring.backends.macOS'})()

    class Locked(FakeKeyring):
        def get_keyring(self):
            return backend

        def get_password(self, service, username):
            raise AssertionError('the status read a secret')

    asked = []

    def run(args, **kwargs):
        asked.append(args)
        return type('Done', (), {'returncode': 0})()

    monkeypatch.setattr(credentials, '_keyring', Locked)
    monkeypatch.setattr(credentials.subprocess, 'run', run)
    assert credentials.status('a@b.test') == (credentials.KEYCHAIN, 'a@b.test')
    # attributes only: -g or -w would decrypt the entry and prompt
    assert not {'-g', '-w'} & set(asked[0])


def test_a_known_email_saves_the_second_keychain_read(fake):
    fake.store[(credentials.SERVICE, 'a@b.test')] = 'pw'
    assert credentials.load('a@b.test').password == 'pw'


def test_half_a_pair_is_refused(fake):
    with pytest.raises(RuntimeError, match='required'):
        credentials.store('runner@example.com', '')
    with pytest.raises(RuntimeError, match='required'):
        credentials.store('', 'hunter2')
