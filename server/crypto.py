"""Password hashing (PBKDF2-HMAC-SHA256) and TOTP MFA cryptographic primitives."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    return salt.hex() + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000).hex()


def password_ok(password: str, encoded: str) -> bool:
    try:
        salt, digest = encoded.split("$", 1)
        return hmac.compare_digest(
            hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 310000).hex(),
            digest,
        )
    except Exception:
        return False


def _new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_code(secret: str, at: float | None = None) -> str:
    key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8), casefold=True)
    counter = int((time.time() if at is None else at) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 15
    value = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{value:06d}"


def _matching_totp_counter(secret: str, code: str) -> int | None:
    candidate = re.sub(r"[\s-]+", "", str(code or ""))
    if not candidate.isdigit() or len(candidate) != 6:
        return None
    now = time.time()
    for step in (-2, -1, 0, 1, 2):
        counter = int(now // 30) + step
        if hmac.compare_digest(_totp_code(secret, counter * 30), candidate):
            return counter
    return None


def _verify_totp(secret: str, code: str) -> bool:
    return _matching_totp_counter(secret, code) is not None


def _recovery_hash(code: str) -> str:
    return hashlib.sha256(str(code).strip().replace("-", "").upper().encode()).hexdigest()
