"""Garmin credential custody: the OS keychain first, the environment second.

Garmin Connect has no consumer OAuth, so the only way in is an e-mail, a
password and an MFA code. That password is the most sensitive thing this app
touches, so it is never written to a file the app controls: it goes to the
operating system's keychain (Keychain Access on macOS, Secret Service on
Linux, Credential Locker on Windows) via ``keyring``.

A ``GARMIN_EMAIL`` / ``GARMIN_PASSWORD`` pair in the environment or a ``.env``
file is still honoured, because that is what the CLI has always used -- but it
is reported as the weaker source so the UI can say so.

Reading the password can make macOS ask the user for permission, and the
"Always Allow" they answer with is tied to the exact build that asked. So it
is read only when a sign-in needs it; :func:`status` says whether one is
stored without reading it.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass

SERVICE = 'not-a-runner'
EMAIL_KEY = '__garmin_email__'

#: How the credentials in use were obtained.
KEYCHAIN = 'keychain'
ENVIRONMENT = 'environment'
NONE = 'none'


@dataclass(frozen=True)
class Credentials:
    """A Garmin e-mail and password, and where they came from.

    Attributes:
        email: The account e-mail, or ``None`` when nothing is configured.
        password: The account password, or ``None``.
        source: One of :data:`KEYCHAIN`, :data:`ENVIRONMENT` or :data:`NONE`.
    """

    email: str | None
    password: str | None
    source: str

    @property
    def complete(self) -> bool:
        """Whether both halves are present."""
        return bool(self.email and self.password)


def _keyring():
    """Return the ``keyring`` module, or ``None`` when it cannot be used.

    Returns:
        The imported module, or ``None`` if it is absent or has no usable
        backend -- in which case the caller falls back to the environment
        rather than failing.
    """
    try:
        import keyring
        from keyring.backends.fail import Keyring as FailKeyring
    except Exception:  # noqa: BLE001 - any import problem means "no keychain"
        return None
    try:
        if isinstance(keyring.get_keyring(), FailKeyring):
            return None
    except Exception:  # noqa: BLE001
        return None
    return keyring


def keychain_available() -> bool:
    """Whether a usable OS keychain backend is present."""
    return _keyring() is not None


def _is_stored(kr, email: str) -> bool:
    """Whether the keychain holds a password for ``email``.

    On macOS this asks Apple's own ``security`` tool for the entry's
    attributes. Those are not protected, so nothing is decrypted and no
    permission dialog appears -- reading the password to learn the same thing
    is what used to raise one every time the app opened.
    """
    if type(kr.get_keyring()).__module__ != 'keyring.backends.macOS':
        return bool(kr.get_password(SERVICE, email))
    found = subprocess.run(
        ['/usr/bin/security', 'find-generic-password', '-s', SERVICE, '-a', email],
        capture_output=True,
        check=False,
        timeout=10,
    )
    return found.returncode == 0


def status(email: str | None) -> tuple[str, str | None]:
    """Say which account is configured and where, without its password.

    Args:
        email: The account e-mail kept in the settings.

    Returns:
        ``(source, email)``, with ``source`` as on :class:`Credentials`.
    """
    kr = _keyring()
    if kr is not None and email:
        try:
            if _is_stored(kr, email):
                return KEYCHAIN, email
        except Exception:  # noqa: BLE001 - an unreadable keychain is not fatal
            pass
    pair = _from_environment()
    return pair.source, pair.email


def load(email: str | None = None) -> Credentials:
    """Return the credentials to log in with, preferring the keychain.

    Call this only to sign in: on macOS it can raise a permission dialog.

    Args:
        email: The account e-mail when already known, which saves reading a
            second keychain entry -- and a second dialog -- to find it.

    Returns:
        A :class:`Credentials`; ``source`` is :data:`NONE` and both halves are
        ``None`` when nothing is configured anywhere.
    """
    kr = _keyring()
    if kr is not None:
        try:
            email = email or kr.get_password(SERVICE, EMAIL_KEY)
            if email:
                password = kr.get_password(SERVICE, email)
                if password:
                    return Credentials(email, password, KEYCHAIN)
        except Exception:  # noqa: BLE001 - a locked keychain is not fatal
            pass
    return _from_environment()


def _from_environment() -> Credentials:
    """The ``GARMIN_*`` pair from the environment or ``.env``, if complete."""
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except Exception:  # noqa: BLE001
        pass
    email = os.environ.get('GARMIN_EMAIL') or None
    password = os.environ.get('GARMIN_PASSWORD') or None
    if email and password:
        return Credentials(email, password, ENVIRONMENT)
    return Credentials(None, None, NONE)


def store(email: str, password: str) -> Credentials:
    """Put a credential pair in the OS keychain.

    Args:
        email: The Garmin account e-mail.
        password: The account password.

    Returns:
        The stored :class:`Credentials`.

    Raises:
        RuntimeError: If no keychain backend is available, or the write fails.
            The app refuses to fall back to a plaintext file of its own.
    """
    email = (email or '').strip()
    if not email or not password:
        raise RuntimeError('Both an e-mail and a password are required.')
    kr = _keyring()
    if kr is None:
        raise RuntimeError(
            'No OS keychain is available, so the password cannot be stored '
            'safely. Set GARMIN_EMAIL and GARMIN_PASSWORD in the environment '
            'instead.'
        )
    try:
        kr.set_password(SERVICE, email, password)
        kr.set_password(SERVICE, EMAIL_KEY, email)
    except Exception as exc:  # noqa: BLE001 - surfaced to the user as-is
        raise RuntimeError(f'The keychain refused the write: {exc}') from exc
    return Credentials(email, password, KEYCHAIN)


def clear(email: str | None = None) -> bool:
    """Delete any credentials this app put in the keychain.

    Args:
        email: The account e-mail when already known, which saves reading a
            keychain entry to find it.

    Returns:
        ``True`` if something was deleted, ``False`` if there was nothing to
        delete or no keychain to delete it from. Credentials supplied through
        the environment are not the app's to remove.
    """
    kr = _keyring()
    if kr is None:
        return False
    removed = False
    try:
        email = email or kr.get_password(SERVICE, EMAIL_KEY)
        if email:
            try:
                kr.delete_password(SERVICE, email)
                removed = True
            except Exception:  # noqa: BLE001 - already gone
                pass
        try:
            kr.delete_password(SERVICE, EMAIL_KEY)
            removed = True
        except Exception:  # noqa: BLE001 - already gone
            pass
    except Exception:  # noqa: BLE001
        return removed
    return removed
