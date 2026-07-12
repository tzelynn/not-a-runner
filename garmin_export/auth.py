"""Garmin login with token-cache resume and interactive MFA."""
import os
from dotenv import load_dotenv

TOKEN_DIR = os.path.expanduser("~/.garmin_export")


def _default_factory(**kwargs):
    from garminconnect import Garmin
    return Garmin(**kwargs)


def get_client(token_dir: str = TOKEN_DIR, mfa_prompt=input,
               garmin_factory=None):
    factory = garmin_factory or _default_factory
    os.makedirs(token_dir, exist_ok=True)

    # 1. Try to resume an existing session from cached tokens.
    try:
        client = factory()
        client.login(tokenstore=token_dir)
        return client
    except Exception:  # noqa: BLE001 - any resume failure -> fresh login
        pass

    # 2. Fresh login using credentials, handling MFA via prompt callback.
    load_dotenv()
    email = os.environ["GARMIN_EMAIL"]
    password = os.environ["GARMIN_PASSWORD"]
    client = factory(email=email, password=password, prompt_mfa=mfa_prompt)
    client.login()
    client.garth_dump(token_dir)
    return client
