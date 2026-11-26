# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0

"""A deployed server (AUTH_REQUIRED) refuses to start without Cognito."""
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

COGNITO = ("COGNITO_USER_POOL_ID", "COGNITO_CLIENT_ID", "COGNITO_DOMAIN")


def _auth(monkeypatch, **env):
    for name in COGNITO + ("AUTH_REQUIRED",):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    import auth
    return importlib.reload(auth)


def test_required_without_cognito_refuses_to_start(monkeypatch):
    auth = _auth(monkeypatch, AUTH_REQUIRED="1", COGNITO_USER_POOL_ID="pool")
    with pytest.raises(RuntimeError, match="COGNITO_CLIENT_ID, COGNITO_DOMAIN"):
        auth.init()


def test_local_without_cognito_runs_without_an_auth_wall(monkeypatch):
    auth = _auth(monkeypatch)
    auth.init()  # no error
    assert auth.AUTH_ENABLED is False and auth.AUTH_REQUIRED is False


ENABLED = dict(COGNITO_USER_POOL_ID="pool", COGNITO_CLIENT_ID="client",
               COGNITO_DOMAIN="example.auth.us-east-1.amazoncognito.com")


@pytest.mark.parametrize("secret", [None, "", "dev-insecure-secret", "short"])
def test_enabled_auth_refuses_a_missing_or_weak_session_key(monkeypatch, secret):
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    if secret is not None:
        monkeypatch.setenv("SESSION_SECRET", secret)
    auth = _auth(monkeypatch, **ENABLED)
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        auth.init()


def test_enabled_auth_starts_with_a_random_session_key(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "x" * 64)
    auth = _auth(monkeypatch, **ENABLED)
    monkeypatch.setattr(auth, "_fetch_client_secret", lambda: "s")
    monkeypatch.setattr(auth, "_get_jwks", lambda: {})
    auth.init()  # no error


def test_a_cookie_signed_with_another_key_is_rejected(monkeypatch):
    from itsdangerous import URLSafeTimedSerializer
    monkeypatch.setenv("SESSION_SECRET", "k" * 64)
    auth = _auth(monkeypatch, **ENABLED)
    forged = URLSafeTimedSerializer("ProvablyCorrectChatbotStack123456789012",
                                    salt="chatbot-session").dumps({"sub": "x"})

    class Req:
        cookies = {auth.SESSION_COOKIE: forged}
    assert auth.current_user(Req()) is None
    Req.cookies = {auth.SESSION_COOKIE: auth._issue_session({"sub": "u"})}
    assert auth.current_user(Req())["sub"] == "u"


def teardown_module(module):
    # Leave the module as the environment configures it for later tests.
    import auth
    importlib.reload(auth)
