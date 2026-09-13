import pytest

from runner_app import security


@pytest.mark.parametrize(
    'header',
    [
        '127.0.0.1',
        '127.0.0.1:8765',
        'localhost',
        'localhost:8765',
        '[::1]',
        '[::1]:8765',
        'LOCALHOST:8765',
    ],
)
def test_the_loopback_names_are_accepted(header):
    assert security.host_is_loopback(header)


@pytest.mark.parametrize(
    'header',
    [
        None,
        '',
        'evil.example',
        'evil.example:8765',
        # the shape of a DNS-rebinding attack: a hostile name resolving here
        'rebind.attacker.test:8765',
        '192.168.1.14:8765',
        '0.0.0.0:8765',
        'localhost.attacker.test',
    ],
)
def test_everything_else_is_refused(header):
    assert not security.host_is_loopback(header)


def test_every_token_is_different_and_long_enough():
    tokens = {security.new_token() for _ in range(20)}
    assert len(tokens) == 20
    assert all(len(t) >= 32 for t in tokens)


def test_the_policy_forbids_reaching_off_the_machine():
    assert "default-src 'none'" in security.CSP
    assert "connect-src 'self'" in security.CSP
    # inline styles are needed by the self-contained report; inline script is not
    assert "style-src 'self' 'unsafe-inline'" in security.CSP
    assert "script-src 'self'" in security.CSP
    assert 'unsafe-inline' not in security.CSP.split('script-src')[1].split(';')[0]
