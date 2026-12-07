import pytest

# Seed rows, by id. Used to pick a claim in a known starting status.
SUBMITTED, APPROVED, REJECTED, PAID = 3, 2, 4, 1


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_list_shows_all_seed_claims(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Kericho Highlands Clinic" in response.data


def test_list_is_newest_first(client):
    body = client.get("/").get_data(as_text=True)
    # Kericho is the most recent seed row, Riverside the oldest.
    assert body.index("Kericho Highlands Clinic") < body.index("Riverside Medical Centre")


@pytest.mark.parametrize("status,expected", [
    ("submitted", 4), ("approved", 2), ("rejected", 1), ("paid", 2),
])
def test_status_filter(client, status, expected):
    body = client.get(f"/?status={status}").get_data(as_text=True)
    assert body.count(f'data-status="{status}"') == expected


def test_unknown_status_filter_is_rejected(client):
    assert client.get("/?status=nonsense").status_code == 400


def test_new_claim_form_renders(client):
    assert client.get("/claims/new").status_code == 200


def test_create_claim(client):
    response = client.post("/claims", data={
        "facility": "Test Clinic",
        "insurer": "Test Cover",
        "member_number": "MB-500001",
        "amount_kes": "1500.50",
    })
    assert response.status_code == 302
    assert b"MB-500001" in client.get("/").data


@pytest.mark.parametrize("field,value", [
    ("facility", ""),
    ("facility", "   "),
    ("insurer", ""),
    ("member_number", ""),
    ("amount_kes", ""),
    ("amount_kes", "0"),
    ("amount_kes", "-5"),
    ("amount_kes", "abc"),
    ("amount_kes", "NaN"),
    ("amount_kes", "Infinity"),
    ("amount_kes", "1.234"),
    ("facility", "x" * 121),
    ("insurer", "x" * 81),
    ("member_number", "x" * 31),
])
def test_invalid_claim_is_rejected(client, field, value):
    form = {
        "facility": "Test Clinic",
        "insurer": "Test Cover",
        "member_number": "MB-500002",
        "amount_kes": "100",
    }
    form[field] = value
    assert client.post("/claims", data=form).status_code == 400


def test_rejected_claim_is_not_saved(client):
    before = client.get("/").get_data(as_text=True).count('data-status="')
    client.post("/claims", data={
        "facility": "", "insurer": "X", "member_number": "Y", "amount_kes": "10",
    })
    after = client.get("/").get_data(as_text=True).count('data-status="')
    assert before == after


@pytest.mark.parametrize("claim_id,new_status", [
    (SUBMITTED, "approved"),
    (SUBMITTED, "rejected"),
    (APPROVED, "paid"),
])
def test_allowed_status_moves(client, claim_id, new_status):
    response = client.post(f"/claims/{claim_id}/status", data={"status": new_status})
    assert response.status_code == 302


@pytest.mark.parametrize("claim_id,new_status", [
    (SUBMITTED, "paid"),        # must go through approved first
    (SUBMITTED, "submitted"),   # not a move
    (APPROVED, "submitted"),    # no going back
    (APPROVED, "rejected"),     # only paid follows approved
    (REJECTED, "approved"),     # rejected is final
    (REJECTED, "paid"),
    (PAID, "approved"),         # paid is final
    (PAID, "rejected"),
])
def test_forbidden_status_moves(client, claim_id, new_status):
    response = client.post(f"/claims/{claim_id}/status", data={"status": new_status})
    assert response.status_code == 400


def test_unknown_status_value_is_rejected(client):
    response = client.post(f"/claims/{SUBMITTED}/status", data={"status": "nonsense"})
    assert response.status_code == 400


def test_unknown_claim_is_404(client):
    response = client.post("/claims/9999/status", data={"status": "approved"})
    assert response.status_code == 404


def test_status_change_persists(client):
    client.post(f"/claims/{SUBMITTED}/status", data={"status": "approved"})
    body = client.get("/?status=approved").get_data(as_text=True)
    assert body.count('data-status="approved"') == 3


def test_metrics_exposes_the_three_signals(client):
    body = client.get("/metrics").get_data(as_text=True)
    assert "claims_http_requests_total" in body
    assert "claims_http_request_duration_seconds" in body
    for status in ("submitted", "approved", "rejected", "paid"):
        assert f'claims_total{{status="{status}"}}' in body


def test_metrics_does_not_count_itself(client):
    body = client.get("/metrics").get_data(as_text=True)
    assert 'endpoint="metrics"' not in body

# --------------------------------------------------------------- summary bar


def test_summary_totals_cover_every_claim(client):
    body = client.get("/").get_data(as_text=True)
    # The nine seed rows add up to this. The exact figure is on the title
    # attribute even though the headline is shortened.
    assert 'title="KES 134,741.50"' in body
    assert "across 9 claims" in body


def test_summary_ignores_the_status_filter(client):
    """The summary describes the whole book, so filtering must not change it.

    It is drawn above a filtered table, and a summary that moved with the
    filter would be read as the totals for everything.
    """
    body = client.get("/?status=rejected").get_data(as_text=True)
    assert "across 9 claims" in body
    # ...while the table below it is genuinely filtered.
    assert body.count('data-status="') == 1


def test_pipeline_draws_one_segment_per_occupied_status(client):
    body = client.get("/").get_data(as_text=True)
    for status in ("submitted", "approved", "rejected", "paid"):
        assert f'pipeline-seg is-{status}' in body


def test_pipeline_omits_a_status_with_no_claims(client):
    import db

    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM claims WHERE status = 'rejected'")
        conn.commit()

    body = client.get("/").get_data(as_text=True)
    assert "pipeline-seg is-rejected" not in body
    # The legend still names it, so the status does not vanish from the page.
    assert "dot is-rejected" in body


@pytest.mark.parametrize("amount,expected", [
    ("0", "0"),
    ("980.00", "980"),
    ("1250.50", "1.25K"),
    ("49400.50", "49.40K"),
    ("1000000", "1M"),
    ("1250000", "1.25M"),
    ("2500000000", "2.50B"),
])
def test_short_money_formatting(flask_app, amount, expected):
    from decimal import Decimal

    import app as app_module

    assert app_module.format_kes_short(Decimal(amount)) == expected


# ------------------------------------------------------------ static assets


@pytest.mark.parametrize("path", ["/static/css/app.css", "/static/js/app.js"])
def test_front_end_assets_are_served(client, path):
    """Catches the static directory being left out of the container image.

    Without this the page would still return 200 and simply render unstyled,
    which a health check would never notice.
    """
    response = client.get(path)
    assert response.status_code == 200
    assert len(response.data) > 1000


def test_page_links_both_assets(client):
    body = client.get("/").get_data(as_text=True)
    assert "css/app.css" in body
    assert "js/app.js" in body
