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
import time

from .http import fetch_json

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


def verify(token: str, client_id: str, allowed: set[str], now: float | None = None, keys=None) -> str:
    """Returns the signed-in email address, or raises AuthError."""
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
    if not claims.get("email_verified") or email not in allowed:
        raise AuthError("this account isn't allowed")
    return email
