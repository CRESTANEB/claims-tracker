import os
import sys
from pathlib import Path

import psycopg
import pytest
from flask.testing import FlaskClient

APP_DIR = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP_DIR))

# Fixed test credentials. These only ever exist in the throwaway test
# database created below, and never in .env or in any deployed environment.
TEST_SECRET_KEY = "test-only-signing-key"
CLERK_PASSWORD = "test-only-clerk-password"
MANAGER_PASSWORD = "test-only-manager-password"


def _use_a_separate_database():
    """Point the whole suite at its own database, and create it if needed.

    This suite truncates and reseeds the claims table before every test. It
    used to do that against whatever DB_NAME was configured, which locally is
    the same database the development app serves -- so running the tests
    silently deleted any claim that had been entered by hand. That is how a
    claim appeared to "not save".

    Appending the suffix here, rather than relying on anyone to set DB_NAME
    correctly, means the tests cannot reach live data even when run with a
    production .env sourced into the shell.
    """
    name = os.environ.get("DB_NAME", "claims")
    if not name.endswith("_test"):
        name = f"{name}_test"

    admin = psycopg.connect(
        host=os.environ["DB_HOST"],
        port=os.environ.get("DB_PORT", "5432"),
        # CREATE DATABASE cannot run inside a transaction, and connecting to
        # the database being created is impossible, so this goes via the
        # always-present `postgres` database.
        dbname="postgres",
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        connect_timeout=5,
        autocommit=True,
    )
    with admin:
        with admin.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
            if cur.fetchone() is None:
                # The name is built from configuration, not from a request,
                # and an identifier cannot be a bound parameter.
                cur.execute(f'CREATE DATABASE "{name}"')

    os.environ["DB_NAME"] = name
    return name


TEST_DB_NAME = _use_a_separate_database()

os.environ.setdefault("SECRET_KEY", TEST_SECRET_KEY)
os.environ["CLERK_USERNAME"] = "clerk"
os.environ["CLERK_PASSWORD"] = CLERK_PASSWORD
os.environ["MANAGER_USERNAME"] = "manager"
os.environ["MANAGER_PASSWORD"] = MANAGER_PASSWORD


def test_database_is_not_the_app_database():
    """A guard, not a convenience: it fails the suite rather than the data."""
    assert os.environ["DB_NAME"].endswith("_test")


class CsrfClient(FlaskClient):
    """A test client that carries this session's CSRF token, like a browser.

    A browser receives the token in the rendered form and sends it back. A
    test client does not render forms, so without this every test about
    claims would also have to be a test about CSRF plumbing, which buries
    the thing it is actually checking.

    A test that passes its own `csrf_token` keeps it, so the tests that are
    about CSRF can still send a wrong one or none at all.
    """

    def post(self, *args, **kwargs):
        data = kwargs.get("data")
        # `data` is absent entirely on a post that carries no fields, such as
        # /logout. That still needs the token, so None is handled as well as
        # a dict.
        if data is None or (isinstance(data, dict) and "csrf_token" not in data):
            with self.session_transaction() as sess:
                token = sess.get("csrf")
            if token:
                kwargs["data"] = dict(data or {}, csrf_token=token)
        return super().post(*args, **kwargs)


@pytest.fixture(scope="session")
def flask_app():
    # Importing the module runs init_db(), which creates the tables, seeds
    # the claims and creates the two accounts.
    import app as app_module

    app_module.app.config.update(TESTING=True)
    app_module.app.test_client_class = CsrfClient
    return app_module.app


@pytest.fixture(autouse=True)
def reset_data(flask_app):
    """Every test starts from the same nine seed rows with ids 1-9.

    Without this the status tests pass once and then fail, because the first
    run moves claims into final states.

    The accounts are reset too, so a test that locks an account by failing
    logins does not leave it locked for everything that follows.
    """
    import db

    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE claims RESTART IDENTITY")
            cur.execute(APP_DIR.joinpath("seed.sql").read_text())
            cur.execute("UPDATE users SET failed_logins = 0, locked_until = NULL")
        conn.commit()
    yield


@pytest.fixture
def anon(flask_app):
    """A client that has not signed in."""
    return flask_app.test_client()


def sign_in(client, username, password):
    # Fetch the form first, which is what issues the CSRF token, exactly as
    # a browser would before submitting it.
    client.get("/login")
    return client.post("/login", data={"username": username, "password": password})


@pytest.fixture
def clerk(flask_app):
    client = flask_app.test_client()
    assert sign_in(client, "clerk", CLERK_PASSWORD).status_code == 302
    return client


@pytest.fixture
def manager(flask_app):
    client = flask_app.test_client()
    assert sign_in(client, "manager", MANAGER_PASSWORD).status_code == 302
    return client


@pytest.fixture
def client(manager):
    """The default client for tests about claims rather than about access.

    A manager, because that role can reach every route.
    """
    return manager
