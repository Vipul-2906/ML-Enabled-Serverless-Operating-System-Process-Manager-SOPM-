"""Local API tokens and signed sessions for the public website."""

import hashlib
import hmac
import json
import logging
import os
import re
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.flask_client import OAuth
from flask import g, jsonify, redirect, request, session
from joserfc.errors import JoseError
from requests import RequestException

from common import ApiError, PUBLIC_MODE, require_secret

logger = logging.getLogger(__name__)


def configure_auth(app, internal_token):
    """Register only the authentication mechanisms for the selected deployment."""
    if not PUBLIC_MODE:
        configure_local_auth(app, internal_token)
        return

    public_url = (os.getenv("SOPM_PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").rstrip("/")
    parsed = urlsplit(public_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or any(
        (parsed.path, parsed.query, parsed.fragment)
    ):
        raise RuntimeError("SOPM_PUBLIC_URL must be an HTTPS origin")
    session_key = require_secret("SOPM_SESSION_SECRET")
    if session_key == internal_token:
        raise RuntimeError("SOPM_SESSION_SECRET and the internal token must be distinct")
    app.config.update(
        SECRET_KEY=session_key,
        SESSION_COOKIE_NAME="__Host-sopm",
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
    )
    client_id = os.getenv("SOPM_GOOGLE_CLIENT_ID")
    client_secret = os.getenv("SOPM_GOOGLE_CLIENT_SECRET")
    if bool(client_id) != bool(client_secret):
        raise RuntimeError("Google sign-in requires both client ID and client secret")
    login_enabled = bool(client_id and client_secret)
    oauth = OAuth(app)
    if login_enabled:
        oauth.register(
            name="google",
            client_id=client_id,
            client_secret=client_secret,
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid", "code_challenge_method": "S256", "default_timeout": 7},
        )

    @app.before_request
    def authenticate_browser():
        if request.method not in ("GET", "HEAD", "OPTIONS") and (
            request.path.startswith("/api/") or request.path.startswith("/auth/")
        ):
            # Never derive the expected origin from an inbound Host or forwarding header.
            if request.headers.get("Origin") != public_url:
                raise ApiError("Request origin is not allowed", 403)
        if not request.path.startswith("/api/") or request.path in {"/api/session", "/api/demo/cases"}:
            return
        if request.path.startswith("/api/demo/"):
            guest = session.get("guest")
            if not guest and request.endpoint == "submit_demo":
                return
            if not guest:
                raise ApiError("Run a demo case to start a session", 401)
            g.owner = guest
            return
        g.owner = session.get("account")
        if not g.owner:
            raise ApiError("Sign in to access your workspace", 401)

    @app.get("/api/session")
    def session_status():
        return jsonify(mode="public", signed_in=bool(session.get("account")), sign_in_enabled=login_enabled)

    @app.get("/auth/login")
    def login():
        if not login_enabled:
            raise ApiError("Account sign-in is unavailable", 404)
        # Remove any abandoned OAuth state before starting another sign-in attempt.
        for key in tuple(session):
            if key.startswith("_state_google_"):
                session.pop(key)
        try:
            return oauth.google.authorize_redirect(public_url + "/auth/callback")
        except (OAuthError, RequestException) as error:
            logger.warning("OIDC authorization failed: %s", type(error).__name__)
            return redirect("/?" + urlencode({"sign_in": "unavailable"}))

    @app.get("/auth/callback")
    def callback():
        if not login_enabled:
            raise ApiError("Account sign-in is unavailable", 404)
        try:
            token = oauth.google.authorize_access_token()
            claims = token["userinfo"]
            issuer, subject = claims["iss"], claims["sub"]
            if not isinstance(subject, str) or not 1 <= len(subject) <= 255:
                raise ValueError("Missing provider subject")
        except (OAuthError, JoseError, RequestException, KeyError, TypeError, ValueError) as error:
            logger.warning("OIDC callback failed: %s", type(error).__name__)
            return redirect("/?" + urlencode({"sign_in": "failed"}))
        # Store a stable owner key and discard all identity tokens and claims.
        account = hashlib.sha256(f"{issuer}\0{subject}".encode()).hexdigest()
        session.clear()
        session.permanent = True
        session["account"] = f"oidc-{account}"
        return redirect("/")

    @app.post("/auth/logout")
    def logout():
        session.clear()
        return jsonify(signed_in=False)


def configure_local_auth(app, internal_token):
    owner_tokens = {"demo": require_secret("SOPM_API_TOKEN")}
    extra_tokens = json.loads(os.getenv("SOPM_API_TOKENS") or "{}")
    if not isinstance(extra_tokens, dict) or "demo" in extra_tokens:
        raise RuntimeError("SOPM_API_TOKENS must map additional owner names to tokens")
    for owner, token in extra_tokens.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", owner) or owner.startswith(("guest-", "oidc-")):
            raise RuntimeError("Invalid owner name in SOPM_API_TOKENS")
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]{32,}", token):
            raise RuntimeError("Additional API tokens must contain at least 32 printable ASCII characters")
        owner_tokens[owner] = token
    if len(set(owner_tokens.values()) | {internal_token}) != len(owner_tokens) + 1:
        raise RuntimeError("API tokens and the internal token must be distinct")

    @app.get("/api/session")
    def session_status():
        return jsonify(mode="local", signed_in=False, sign_in_enabled=False)

    @app.before_request
    def authenticate_token():
        if not request.path.startswith("/api/") or request.path == "/api/session":
            return
        scheme, _, supplied = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() == "bearer":
            for owner, token in owner_tokens.items():
                if hmac.compare_digest(supplied.encode(), token.encode()):
                    g.owner = owner
                    return
        return jsonify(error="Enter a valid SOPM API token"), 401, {"WWW-Authenticate": "Bearer"}
