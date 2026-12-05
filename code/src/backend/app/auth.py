"""Authentication for Trace: users, password hashing, sessions.

- Passwords: PBKDF2-HMAC-SHA256 with a per-user random salt (stdlib, no native deps); the iteration
  count is configurable (TRACE_PASSWORD_ITERATIONS) and stored with each hash, so it can be raised
  later without invalidating existing accounts.
- Sessions: a random 256-bit token is handed to the client (HttpOnly cookie for the browser,
  or `Authorization: Bearer` for API clients); only its SHA-256 is stored in the database.
- Roles: `admin` (can change the AI assistant configuration and delete stored datasets) and
  `analyst` (everything else). The first account created becomes admin.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select

from .config import AppSettings
from .db import AuthSession, Database, User, utcnow


USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")
MIN_PASSWORD_LEN = 10
COOKIE_NAME = "trace_session"


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Principal:
    username: str
    role: str
    user_id: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


# Used when TRACE_AUTH_ENABLED=false (local/offline runs and the test-suite).
LOCAL_PRINCIPAL = Principal(username="local", role="admin")


def hash_password(password: str, iterations: int) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(
        iterations, base64.b64encode(salt).decode(), base64.b64encode(dk).decode()
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iters, salt_b64, dk_b64 = encoded.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _aware(dt: datetime) -> datetime:
    # SQLite returns naive datetimes; treat them as UTC.
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class AuthService:
    def __init__(self, db: Database, settings: AppSettings) -> None:
        self.db = db
        self.settings = settings
        # Constant-time-ish login: verify against a dummy hash when the user doesn't exist.
        self._dummy_hash = hash_password(secrets.token_hex(8), max(1000, settings.password_iterations))

    # ---- users ------------------------------------------------------------------------------
    def user_count(self) -> int:
        with self.db.session() as s:
            return int(s.scalar(select(func.count()).select_from(User)) or 0)

    def registration_open(self) -> bool:
        return self.settings.allow_registration or self.user_count() == 0

    def create_user(self, username: str, password: str, role: str | None = None) -> Principal:
        username = (username or "").strip()
        if not USERNAME_RE.match(username):
            raise AuthError("Username must be 3-64 characters: letters, digits, '.', '_' or '-'.")
        if len(password or "") < MIN_PASSWORD_LEN:
            raise AuthError(f"Password must be at least {MIN_PASSWORD_LEN} characters.")
        with self.db.session() as s:
            if s.scalar(select(User).where(func.lower(User.username) == username.lower())):
                raise AuthError("That username is already taken.", status=409)
            first = (s.scalar(select(func.count()).select_from(User)) or 0) == 0
            user = User(
                username=username,
                password_hash=hash_password(password, self.settings.password_iterations),
                role=role or ("admin" if first else "analyst"),
            )
            s.add(user)
            s.flush()
            return Principal(username=user.username, role=user.role, user_id=user.id)

    def ensure_bootstrap_admin(self) -> None:
        """Create the admin from TRACE_ADMIN_USERNAME / TRACE_ADMIN_PASSWORD if it doesn't exist yet."""
        name, pw = self.settings.admin_username, self.settings.admin_password
        if not name or not pw:
            return
        with self.db.session() as s:
            if s.scalar(select(User).where(func.lower(User.username) == name.lower())):
                return
        self.create_user(name, pw, role="admin")

    # ---- sessions ---------------------------------------------------------------------------
    def login(self, username: str, password: str) -> tuple[str, Principal, datetime]:
        with self.db.session() as s:
            user = s.scalar(select(User).where(func.lower(User.username) == (username or "").strip().lower()))
            if user is None:
                verify_password(password or "", self._dummy_hash)
                raise AuthError("Invalid username or password.", status=401)
            if not user.is_active or not verify_password(password or "", user.password_hash):
                raise AuthError("Invalid username or password.", status=401)
            token = secrets.token_urlsafe(32)
            expires = utcnow() + timedelta(hours=self.settings.session_hours)
            s.add(AuthSession(token_hash=_token_hash(token), user_id=user.id, expires_at=expires))
            user.last_login_at = utcnow()
            # Opportunistic cleanup of expired sessions.
            s.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
            return token, Principal(username=user.username, role=user.role, user_id=user.id), expires

    def resolve(self, token: str | None) -> Principal | None:
        if not token:
            return None
        with self.db.session() as s:
            sess = s.get(AuthSession, _token_hash(token))
            if sess is None:
                return None
            if _aware(sess.expires_at) < utcnow():
                s.delete(sess)
                return None
            user = s.get(User, sess.user_id)
            if user is None or not user.is_active:
                return None
            return Principal(username=user.username, role=user.role, user_id=user.id)

    def logout(self, token: str | None) -> None:
        if not token:
            return
        with self.db.session() as s:
            s.execute(delete(AuthSession).where(AuthSession.token_hash == _token_hash(token)))

    def change_password(self, principal: Principal, current: str, new: str) -> None:
        if len(new or "") < MIN_PASSWORD_LEN:
            raise AuthError(f"Password must be at least {MIN_PASSWORD_LEN} characters.")
        with self.db.session() as s:
            user = s.get(User, principal.user_id) if principal.user_id else None
            if user is None or not verify_password(current or "", user.password_hash):
                raise AuthError("Current password is incorrect.", status=401)
            user.password_hash = hash_password(new, self.settings.password_iterations)
            # Sign out every other session after a password change.
            s.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
