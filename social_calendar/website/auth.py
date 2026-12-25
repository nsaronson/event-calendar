"""Check a "Sign in with Google" ID token.

The token is a JWT signed by Google with RS256. We check the signature against
Google's published keys, then that it was issued by Google, for our app, is
unexpired, and belongs to an allowed, verified email address.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from ..collecting.fetching import fetch_json

GOOGLE_KEYS = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
# DER prefix of a SHA-256 DigestInfo (RFC 8017, section 9.2)
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")

_keys = {"expires": 0.0, "keys": {}}


class AuthError(Exception):
    pass


def b64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def google_keys(now: float) -> dict:
    if now >= _keys["expires"]:
        jwks = fetch_json(GOOGLE_KEYS)
        _keys["keys"] = {
            k["kid"]: (int.from_bytes(b64(k["n"]), "big"), int.from_bytes(b64(k["e"]), "big"))
            for k in jwks["keys"]
            if k.get("kty") == "RSA"
        }
        _keys["expires"] = now + 3600
    return _keys["keys"]


def rs256_valid(message: bytes, signature: bytes, n: int, e: int) -> bool:
    size = (n.bit_length() + 7) // 8
    if len(signature) != size or int.from_bytes(signature, "big") >= n:
        return False
    decoded = pow(int.from_bytes(signature, "big"), e, n).to_bytes(size, "big")
    digest = SHA256_PREFIX + hashlib.sha256(message).digest()
    padding = size - len(digest) - 3
    if padding < 8:
        return False
    expected = b"\x00\x01" + b"\xff" * padding + b"\x00" + digest
    return hmac.compare_digest(decoded, expected)


def verify(token: str, client_id: str, allowed: set[str] | None, now: float | None = None, keys=None) -> str:
    """Returns the signed-in email address, or raises AuthError."""
    return verify_claims(token, client_id, allowed, now, keys)["email"]


def verify_claims(token: str, client_id: str, allowed: set[str] | None, now: float | None = None, keys=None) -> dict:
    """Checks a Google sign-in token; returns {"email", "name"}. allowed=None is any account."""
    now = time.time() if now is None else now
    try:
        head, body, sig = token.split(".")
        header, claims = json.loads(b64(head)), json.loads(b64(body))
        signature = b64(sig)
    except (ValueError, TypeError) as error:
        raise AuthError("malformed token") from error
    if header.get("alg") != "RS256":
        raise AuthError("unexpected algorithm")
    keys = google_keys(now) if keys is None else keys
    if header.get("kid") not in keys:
        raise AuthError("unknown signing key")
    if not rs256_valid(f"{head}.{body}".encode(), signature, *keys[header["kid"]]):
        raise AuthError("bad signature")
    if claims.get("iss") not in ISSUERS:
        raise AuthError("not issued by Google")
    if claims.get("aud") != client_id:
        raise AuthError("issued for a different app")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now - 60:
        raise AuthError("expired")
    email = str(claims.get("email", "")).lower()
    if not email or not claims.get("email_verified") or (allowed is not None and email not in allowed):
        raise AuthError("this account isn't allowed")
    return {"email": email, "name": str(claims.get("given_name") or claims.get("name") or email.split("@")[0])}


# ------------------------------------------------------------ our own logins
# Google's sign-in token lasts an hour. After checking it once, we hand out
# our own signed login that lasts 30 days.

SESSION_DAYS = 30
SECRET_FILE = Path(__file__).resolve().parent.parent.parent / ".secrets" / "session.key"
_secret: bytes | None = None


def secret() -> bytes:
    global _secret
    if _secret is None:
        if os.environ.get("SESSION_SECRET"):
            _secret = os.environ["SESSION_SECRET"].encode()
        elif os.environ.get("SSM_PREFIX") and os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
            import boto3

            found = boto3.client("ssm").get_parameter(
                Name=f"{os.environ['SSM_PREFIX']}/session-secret", WithDecryption=True)
            _secret = found["Parameter"]["Value"].encode()
        else:  # this computer: made on first use, kept in .secrets/ (never committed)
            if not SECRET_FILE.exists():
                SECRET_FILE.parent.mkdir(exist_ok=True)
                SECRET_FILE.write_text(secrets.token_urlsafe(48))
            _secret = SECRET_FILE.read_text().strip().encode()
    return _secret


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _sign(text: str, key: bytes) -> str:
    return _b64e(hmac.new(key, text.encode(), hashlib.sha256).digest())


def make_session(email: str, name: str, key: bytes, now: float | None = None) -> tuple[str, int]:
    expires = int((time.time() if now is None else now) + SESSION_DAYS * 86400)
    body = _b64e(json.dumps({"e": email, "n": name, "x": expires}).encode())
    return f"s1.{body}.{_sign('session:' + body, key)}", expires


def read_session(token: str, key: bytes, allowed: set[str] | None, now: float | None = None) -> str:
    try:
        _, body, mac = token.split(".")
        claims = json.loads(b64(body))
    except (ValueError, TypeError) as error:
        raise AuthError("malformed login") from error
    if not hmac.compare_digest(mac, _sign("session:" + body, key)):
        raise AuthError("bad login")
    if claims.get("x", 0) < (time.time() if now is None else now):
        raise AuthError("login expired")
    if not claims.get("e") or (allowed is not None and claims["e"] not in allowed):
        raise AuthError("this account isn't allowed")
    return claims["e"]


def feed_token(email: str, version: int, key: bytes) -> str:
    """A private link for a calendar app; a new version makes old links stop working."""
    who = _b64e(email.encode())
    return f"f1.{who}.{version}.{_sign(f'feed:{email}:{version}', key)[:32]}"


def read_feed_token(token: str, key: bytes) -> tuple[str, int]:
    try:
        _, who, version, mac = token.split(".")
        email, version = b64(who).decode(), int(version)
    except (ValueError, TypeError) as error:
        raise AuthError("malformed link") from error
    if not hmac.compare_digest(mac, _sign(f"feed:{email}:{version}", key)[:32]):
        raise AuthError("bad link")
    return email, version
