"""Operator-only PostgreSQL credential recovery.

The operator supplies the new password through RESET_USER_PASSWORD, never argv.
This resets the user's password and MFA enrollment, increments the session version,
revokes all active sessions, and records an audit event. It does not send email.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310000)
    return salt.hex() + "$" + digest.hex()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="Confirm this operator-initiated reset")
    args = parser.parse_args()
    database_url = os.getenv("DATABASE_URL", "").strip()
    email = os.getenv("RESET_USER_EMAIL", "").strip().lower()
    password = os.getenv("RESET_USER_PASSWORD", "")
    if not database_url.startswith(("postgresql://", "postgres://")):
        parser.error("DATABASE_URL must point to the PostgreSQL application database.")
    if not args.confirm:
        parser.error("Credential recovery requires --confirm.")
    if "@" not in email or len(email) > 254:
        parser.error("Set RESET_USER_EMAIL to the target account email.")
    if not 16 <= len(password) <= 200:
        parser.error("Set RESET_USER_PASSWORD to a 16–200 character temporary password.")

    with psycopg.connect(database_url, row_factory=dict_row) as db:
        db.execute("SELECT set_config('app.auth_lookup','true',true)")
        user = db.execute(
            "SELECT id,org_id FROM users WHERE email=%s AND active=1",
            (email,),
        ).fetchone()
        if not user:
            parser.error("No active account matched RESET_USER_EMAIL.")
        db.execute("SELECT set_config('app.current_org_id',%s,true)", (str(user["org_id"]),))
        db.execute("SELECT set_config('app.auth_lookup','false',true)")
        db.execute(
            """UPDATE users
               SET password_hash=%s,mfa_enabled=0,mfa_secret='',mfa_pending_secret='',
                   mfa_recovery_codes='[]',session_version=session_version+1
               WHERE id=%s""",
            (password_hash(password), user["id"]),
        )
        db.execute("DELETE FROM sessions WHERE user_id=%s", (user["id"],))
        rate_secret=(os.getenv("LOGIN_RATE_LIMIT_SECRET") or os.getenv("ADMIN_PASSWORD") or "harborlight-development-rate-limit-key").encode("utf-8")
        account_bucket=hmac.new(rate_secret,("account\\\\0"+email).encode("utf-8"),hashlib.sha256).hexdigest()
        db.execute("DELETE FROM login_rate_limits WHERE bucket_hash=%s",(account_bucket,))
        db.execute(
            """INSERT INTO audit_log(user_id,action,detail,created_at,org_id)
               VALUES(NULL,%s,%s,%s,%s)""",
            (
                "operator_credential_recovery",
                "Operator reset credentials and MFA for user id " + str(user["id"]) + "; all sessions revoked.",
                datetime.now(timezone.utc).isoformat(),
                user["org_id"],
            ),
        )
    print("Credential recovery completed. Deliver the temporary password through a verified, separate channel.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
