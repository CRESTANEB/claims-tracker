import sys
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP_DIR))


@pytest.fixture(scope="session")
def flask_app():
    # Importing the module runs init_db(), which creates the table and seeds it.
    import app as app_module

    app_module.app.config.update(TESTING=True)
    return app_module.app


@pytest.fixture(autouse=True)
def reset_data(flask_app):
    """Every test starts from the same nine seed rows with ids 1-9.

    Without this the status tests pass once and then fail, because the first
    run moves claims into final states.
    """
    import db

    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE claims RESTART IDENTITY")
            cur.execute(APP_DIR.joinpath("seed.sql").read_text())
        conn.commit()
    yield


@pytest.fixture
def client(flask_app):
    return flask_app.test_client()
