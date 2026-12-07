"""Authentication and authorisation.

Kept separate from test_app.py, which is about claims. These are about who
may reach them.
"""
import pytest

from conftest import CLERK_PASSWORD, MANAGER_PASSWORD, sign_in

SUBMITTED = 3


# ------------------------------------------------------------- locked doors


@pytest.mark.parametrize("path", ["/", "/claims/new", "/?status=paid"])
def test_pages_require_a_signed_in_user(anon, path):
    response = anon.get(path)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_creating_a_claim_requires_a_signed_in_user(anon):
    response = anon.post("/claims", data={
        "facility": "X", "insurer": "Y", "member_number": "Z", "amount_kes": "10",
    })
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_changing_status_requires_a_signed_in_user(anon):
    response = anon.post(f"/claims/{SUBMITTED}/status", data={"status": "approved"})
    assert response.status_code == 302


@pytest.mark.parametrize("path", ["/health", "/metrics"])
def test_operational_endpoints_stay_open(anon, path):
    """The Docker health check, Nginx and Prometheus cannot sign in.

    Neither is reachable from the internet: the app listens on loopback and
    Nginx does not proxy /metrics.
    """
    assert anon.get(path).status_code == 200


# ------------------------------------------------------------------ signing in


def test_correct_password_signs_in(anon):
    assert sign_in(anon, "manager", MANAGER_PASSWORD).status_code == 302


def test_wrong_password_is_refused(anon):
    response = sign_in(anon, "manager", "not-the-password")
    assert response.status_code == 401
    assert "Incorrect username or password" in response.get_data(as_text=True)


def test_unknown_user_gets_the_same_message_as_a_wrong_password(anon, flask_app):
    """Otherwise the login page tells an attacker which accounts exist."""
    unknown = sign_in(anon, "nobody-here", "whatever").get_data(as_text=True)

    other = flask_app.test_client()
    wrong = sign_in(other, "manager", "not-the-password").get_data(as_text=True)

    assert "Incorrect username or password" in unknown
    assert "Incorrect username or password" in wrong


def test_account_locks_after_repeated_failures(anon, flask_app):
    import auth

    for _ in range(auth.MAX_FAILED_LOGINS):
        sign_in(anon, "clerk", "wrong")

    # Even the right password is refused once the account is locked.
    response = sign_in(flask_app.test_client(), "clerk", CLERK_PASSWORD)
    assert response.status_code == 401
    assert "locked" in response.get_data(as_text=True).lower()


def test_a_success_clears_the_failure_count(anon, flask_app):
    import auth
    import db

    for _ in range(auth.MAX_FAILED_LOGINS - 1):
        sign_in(anon, "clerk", "wrong")

    assert sign_in(flask_app.test_client(), "clerk", CLERK_PASSWORD).status_code == 302

    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT failed_logins FROM users WHERE username = 'clerk'")
            assert cur.fetchone()[0] == 0


def test_passwords_are_not_stored_in_plain_text(flask_app):
    import db

    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT password_hash FROM users")
            hashes = [row[0] for row in cur.fetchall()]

    assert hashes, "no accounts were created"
    for stored in hashes:
        assert CLERK_PASSWORD not in stored
        assert MANAGER_PASSWORD not in stored
        assert stored.startswith("scrypt:") or stored.startswith("pbkdf2:")


def test_sign_out_ends_the_session(manager):
    assert manager.post("/logout").status_code == 302
    assert manager.get("/").status_code == 302


def test_next_cannot_point_off_site(anon):
    """A login page that redirects anywhere is a phishing tool."""
    anon.get("/login")
    response = anon.post(
        "/login?next=https://example.com/stolen",
        data={"username": "manager", "password": MANAGER_PASSWORD},
    )
    assert response.status_code == 302
    assert "example.com" not in response.headers["Location"]


# ----------------------------------------------------------------- the roles


def test_a_clerk_may_record_a_claim(clerk):
    response = clerk.post("/claims", data={
        "facility": "Clerk Clinic", "insurer": "Test Cover",
        "member_number": "MB-900001", "amount_kes": "500.00",
    })
    assert response.status_code == 302
    assert "Clerk Clinic" in clerk.get("/").get_data(as_text=True)


def test_a_clerk_may_not_decide_a_claim(clerk):
    response = clerk.post(f"/claims/{SUBMITTED}/status", data={"status": "approved"})
    assert response.status_code == 403


def test_a_clerk_is_not_offered_the_buttons(clerk):
    """The server refuses the action anyway; this stops the UI implying it."""
    body = clerk.get("/").get_data(as_text=True)
    assert "/status" not in body


def test_a_manager_may_decide_a_claim(manager):
    response = manager.post(f"/claims/{SUBMITTED}/status", data={"status": "approved"})
    assert response.status_code == 302


def test_a_manager_is_offered_the_buttons(manager):
    assert "/status" in manager.get("/").get_data(as_text=True)


# ----------------------------------------------------------------- audit trail


def test_the_recorder_is_recorded(clerk):
    clerk.post("/claims", data={
        "facility": "Audited Clinic", "insurer": "Test Cover",
        "member_number": "MB-900002", "amount_kes": "750.00",
    })
    assert "by clerk" in clerk.get("/").get_data(as_text=True)


def test_the_decider_is_recorded(manager):
    manager.post(f"/claims/{SUBMITTED}/status", data={"status": "approved"})
    body = manager.get("/?status=approved").get_data(as_text=True)
    assert "approved by manager" in body


# ------------------------------------------------------------------- CSRF


def test_a_post_without_a_token_is_refused(manager):
    response = manager.post(
        f"/claims/{SUBMITTED}/status",
        data={"status": "approved", "csrf_token": ""},
    )
    assert response.status_code == 400


def test_a_post_with_the_wrong_token_is_refused(manager):
    response = manager.post(
        f"/claims/{SUBMITTED}/status",
        data={"status": "approved", "csrf_token": "not-the-right-token"},
    )
    assert response.status_code == 400


def test_a_refused_post_changes_nothing(manager):
    manager.post(
        f"/claims/{SUBMITTED}/status",
        data={"status": "approved", "csrf_token": "wrong"},
    )
    body = manager.get("/").get_data(as_text=True)
    # Still four submitted claims, so nothing moved.
    assert body.count('data-status="submitted"') == 4


def test_signing_in_again_issues_a_new_token(flask_app):
    """A fixed token across sessions would be reusable after sign-out."""
    client = flask_app.test_client()
    sign_in(client, "manager", MANAGER_PASSWORD)
    with client.session_transaction() as sess:
        first = sess["csrf"]

    client.post("/logout")
    sign_in(client, "manager", MANAGER_PASSWORD)
    with client.session_transaction() as sess:
        second = sess["csrf"]

    assert first != second


# ------------------------------------------------------------------ metrics


def test_login_attempts_are_counted(anon, manager):
    sign_in(anon, "manager", "wrong")
    body = manager.get("/metrics").get_data(as_text=True)
    assert "claims_login_attempts_total" in body

# ------------------------------------------------- accounts follow the config


def test_a_changed_password_is_applied_on_restart(flask_app):
    """The environment is the source of truth for these bootstrap accounts.

    Without this, a deployment whose password nobody knows can only be fixed
    by connecting to the database. Changing it is redeploying with a new
    value instead.
    """
    import auth
    import db
    from werkzeug.security import generate_password_hash

    with db.connect() as conn:
        with conn.cursor() as cur:
            # Stand in for an account created with some older password.
            cur.execute(
                "UPDATE users SET password_hash = %s WHERE username = 'manager'",
                (generate_password_hash("the-old-password"),),
            )
        conn.commit()

    client = flask_app.test_client()
    assert sign_in(client, "manager", MANAGER_PASSWORD).status_code == 401

    # What init_db() does on every container start.
    with db.connect() as conn:
        with conn.cursor() as cur:
            auth.seed_users(cur)
        conn.commit()

    assert sign_in(flask_app.test_client(), "manager", MANAGER_PASSWORD).status_code == 302
    assert sign_in(flask_app.test_client(), "manager", "the-old-password").status_code == 401


def test_a_matching_password_is_left_alone(flask_app):
    """Reconciling must not rewrite the hash when nothing has changed."""
    import auth
    import db

    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE username = 'clerk'")
            before = cur.fetchone()[0]
            auth.seed_users(cur)
            cur.execute("SELECT password_hash FROM users WHERE username = 'clerk'")
            after = cur.fetchone()[0]
        conn.commit()

    assert before == after


def test_a_role_with_no_password_configured_is_left_alone(flask_app, monkeypatch):
    """A known default password would be worse than a missing account."""
    import auth
    import db

    monkeypatch.delenv("CLERK_PASSWORD", raising=False)
    monkeypatch.setenv("CLERK_USERNAME", "nobody-configured")

    with db.connect() as conn:
        with conn.cursor() as cur:
            auth.seed_users(cur)
            cur.execute("SELECT count(*) FROM users WHERE username = 'nobody-configured'")
            assert cur.fetchone()[0] == 0
        conn.commit()
