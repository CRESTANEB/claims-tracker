"""Authentication and authorisation.

Session-cookie login with two roles. Kept in its own module so the route
handlers in app.py stay about claims.

Design notes:

- Passwords are stored as Werkzeug scrypt hashes, never in plain text and
  never logged. Werkzeug ships with Flask, so this adds no dependency.
- Failed attempts and the lockout are stored in the database rather than in
  process memory, because Gunicorn runs several workers and an in-memory
  counter would let an attacker get N attempts per worker.
- The CSRF token lives in the signed session and is checked on every POST.
  SameSite=Lax already blocks most cross-site form posts, but it is a browser
  behaviour rather than something this application enforces, so the token is
  the actual control.
"""

import functools
import hmac
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

from flask import abort, g, redirect, request, session, url_for
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash, generate_password_hash

import db

log = logging.getLogger(__name__)

ROLES = ("clerk", "manager")

# A clerk records claims. A manager decides them. Anything a clerk may do, a
# manager may also do, so the manager is listed in both sets below.
MAY_CREATE_CLAIMS = ("clerk", "manager")
MAY_DECIDE_CLAIMS = ("manager",)

MAX_FAILED_LOGINS = 5
LOCKOUT = timedelta(minutes=15)

SESSION_IDLE_LIMIT = timedelta(hours=8)


# --------------------------------------------------------------- user seeding


def seed_users(cur):
    """Reconcile the two accounts with the environment on every start.

    Called from db.init_db() inside the advisory lock, so concurrent workers
    cannot both insert the same username.

    The environment is the source of truth for these two accounts: if the
    configured password differs from the stored hash, the stored hash is
    replaced. That is a deliberate choice for bootstrap accounts, and it has
    one specific purpose -- changing the password is redeploying with a new
    value, rather than connecting to the database to delete a row. Without it
    a deployment can end up with a password nobody knows and no way to change
    it.

    It does mean a restart resets a password changed by any other means.
    There is no other means: there is no password-change screen, and these are
    the only two accounts. For a system with real users this would be wrong,
    and the accounts would be managed rather than configured.

    A missing password variable leaves that account alone rather than
    inventing a default, because a known default password is worse than no
    account at all.
    """
    for role in ROLES:
        username = os.environ.get(f"{role.upper()}_USERNAME", role)
        password = os.environ.get(f"{role.upper()}_PASSWORD")

        if not password:
            log.warning("No %s_PASSWORD set; the %s account was left alone",
                        role.upper(), role)
            continue

        cur.execute("SELECT password_hash FROM users WHERE username = %s", (username,))
        existing = cur.fetchone()

        if existing is None:
            cur.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
                (username, generate_password_hash(password), role),
            )
            # The username is safe to log. The password is not, and is not.
            log.info("Created the %s account %r", role, username)
            continue

        if not check_password_hash(existing[0], password):
            cur.execute(
                "UPDATE users SET password_hash = %s, role = %s, "
                "failed_logins = 0, locked_until = NULL WHERE username = %s",
                (generate_password_hash(password), role, username),
            )
            log.info("Reset the %s account %r from configuration", role, username)


# ------------------------------------------------------------------- sign-in


def _now():
    return datetime.now(timezone.utc)


def attempt_login(username, password):
    """Return (user_dict, None) on success, or (None, reason) on failure.

    `reason` is one of "bad_credentials" or "locked". The caller shows the
    same message for a wrong username and a wrong password, so this cannot be
    used to find out which usernames exist.
    """
    with db.connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, username, password_hash, role, failed_logins, locked_until "
                "FROM users WHERE username = %s FOR UPDATE",
                (username,),
            )
            user = cur.fetchone()

            if user is None:
                # Hash a throwaway value so a missing username takes about as
                # long as a wrong password. Without this the response time
                # tells an attacker which usernames are real.
                check_password_hash(
                    generate_password_hash("timing-equaliser"), password or ""
                )
                conn.commit()
                return None, "bad_credentials"

            if user["locked_until"] and user["locked_until"] > _now():
                conn.commit()
                return None, "locked"

            if not check_password_hash(user["password_hash"], password or ""):
                failed = user["failed_logins"] + 1
                locked = _now() + LOCKOUT if failed >= MAX_FAILED_LOGINS else None
                cur.execute(
                    "UPDATE users SET failed_logins = %s, locked_until = %s WHERE id = %s",
                    (failed, locked, user["id"]),
                )
                conn.commit()
                if locked:
                    log.warning("Locked account %r after %s failed attempts",
                                username, failed)
                return None, "locked" if locked else "bad_credentials"

            # A success clears the counter, so occasional typos over a long
            # period never add up to a lockout.
            cur.execute(
                "UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = %s",
                (user["id"],),
            )
            conn.commit()

    return {"id": user["id"], "username": user["username"], "role": user["role"]}, None


def start_session(user):
    # clear() drops any previous session contents, so a new login never
    # inherits state, and issues a fresh CSRF token at the same time.
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    session["seen_at"] = _now().isoformat()
    session["csrf"] = secrets.token_urlsafe(32)
    session.permanent = True


def end_session():
    session.clear()


def current_user():
    """The signed-in user for this request, or None.

    Read from the signed session cookie rather than the database: the cookie
    is tamper-proof, and a lookup on every request would be a query per page
    view for data that does not change.
    """
    if "user_id" not in session:
        return None
    return {
        "id": session["user_id"],
        "username": session.get("username", ""),
        "role": session.get("role", ""),
    }


def session_expired():
    """True when the session has been idle longer than the limit."""
    seen = session.get("seen_at")
    if not seen:
        return False
    try:
        return datetime.fromisoformat(seen) + SESSION_IDLE_LIMIT < _now()
    except ValueError:
        # An unparseable timestamp means a malformed session. Treat it as
        # expired rather than trusting it.
        return True


def touch_session():
    session["seen_at"] = _now().isoformat()


# ------------------------------------------------------------------- guards


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            # `next` is checked before use in the login view, so this cannot
            # be turned into an open redirect.
            return redirect(url_for("login", next=request.full_path))
        return view(*args, **kwargs)

    return wrapped


def role_required(*roles):
    """Allow the view only for these roles. Implies login_required."""

    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login", next=request.full_path))
            if g.user["role"] not in roles:
                # 403, not 404: the user is known, the action is not theirs.
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def may(*roles):
    """Template helper, so the UI does not offer actions the user cannot take."""
    return g.user is not None and g.user["role"] in roles


# --------------------------------------------------------------------- CSRF


def csrf_token():
    """The token for this session, created on first use."""
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def csrf_ok():
    expected = session.get("csrf")
    supplied = request.form.get("csrf_token", "")
    # compare_digest, not ==, so the comparison does not leak the token
    # through its timing.
    return bool(expected) and hmac.compare_digest(expected, supplied)
