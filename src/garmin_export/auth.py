"""Garmin login with token-cache resume and interactive MFA."""

import logging
import os

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

TOKEN_DIR = os.path.expanduser('~/.garmin_export')


def _default_factory(**kwargs):
    """Construct a real ``Garmin`` client.

    The ``garminconnect`` import is deliberately deferred to here so this
    module -- and the tests that inject a fake factory -- import cleanly
    without the dependency installed.

    Args:
        **kwargs: Forwarded to the ``Garmin`` constructor.

    Returns:
        A new ``garminconnect.Garmin`` instance.
    """
    from garminconnect import Garmin

    return Garmin(**kwargs)


def get_client(
    token_dir: str | None = None,
    mfa_prompt=input,
    garmin_factory=None,
    email: str | None = None,
    password: str | None = None,
    credentials=None,
):
    """Return a logged-in Garmin client, resuming from cached tokens if able.

    Tries to resume a session from the OAuth tokens in ``token_dir`` first. If
    that fails for any reason, falls back to a fresh credential login using
    ``email`` / ``password`` when both are given, else ``GARMIN_EMAIL`` /
    ``GARMIN_PASSWORD`` (loaded from the environment or a ``.env`` file),
    prompting through ``mfa_prompt`` when MFA is required, and
    caches the resulting tokens for next time.

    Args:
        token_dir: Directory holding the cached OAuth tokens; created if
            missing. ``TOKEN_DIR`` when ``None``, looked up at call time so
            that redirecting it (as the tests do) redirects this too.
        mfa_prompt: Callable invoked to obtain the MFA code. Defaults to
            :func:`input`; pass a stub in tests.
        garmin_factory: Callable building the underlying client, for injecting
            a fake. Defaults to :func:`_default_factory`.
        email: Account e-mail for a fresh login. Used only together with
            ``password``; the pair is never mixed with the environment's.
        password: Account password for a fresh login.
        credentials: Callable returning ``(email, password)``, called only if
            the cached tokens did not work. For a caller whose password sits
            behind a permission prompt and should not be read needlessly. Used
            in place of ``email`` / ``password``; whatever it raises propagates.

    Returns:
        An authenticated client exposing the ``garminconnect`` API.

    Raises:
        RuntimeError: If token resume fails and no credentials are configured.
    """
    factory = garmin_factory or _default_factory
    token_dir = token_dir or TOKEN_DIR
    os.makedirs(token_dir, exist_ok=True)

    # 1. Try to resume an existing session from cached tokens.
    try:
        client = factory()
        client.login(tokenstore=token_dir)
        return client
    except Exception as exc:  # noqa: BLE001 - any resume failure -> fresh login
        logger.debug('Token resume failed, falling back to fresh login: %s', exc)

    # 2. Fresh login using credentials, handling MFA via prompt callback.
    if credentials is not None:
        email, password = credentials()
    if not email or not password:
        load_dotenv()
        email = os.environ.get('GARMIN_EMAIL')
        password = os.environ.get('GARMIN_PASSWORD')
    if not email or not password:
        raise RuntimeError(
            'GARMIN_EMAIL and GARMIN_PASSWORD must be set (e.g. in a .env file)'
        )
    client = factory(email=email, password=password, prompt_mfa=mfa_prompt)
    client.login()
    client.garth.dump(token_dir)
    return client
