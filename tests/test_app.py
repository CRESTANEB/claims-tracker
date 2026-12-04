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
    assert body.count(f'class="status status-{status}"') == expected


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
    before = client.get("/").get_data(as_text=True).count('class="status status-')
    client.post("/claims", data={
        "facility": "", "insurer": "X", "member_number": "Y", "amount_kes": "10",
    })
    after = client.get("/").get_data(as_text=True).count('class="status status-')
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
    assert body.count('class="status status-approved"') == 3


def test_metrics_exposes_the_three_signals(client):
    body = client.get("/metrics").get_data(as_text=True)
    assert "claims_http_requests_total" in body
    assert "claims_http_request_duration_seconds" in body
    for status in ("submitted", "approved", "rejected", "paid"):
        assert f'claims_total{{status="{status}"}}' in body


def test_metrics_does_not_count_itself(client):
    body = client.get("/metrics").get_data(as_text=True)
    assert 'endpoint="metrics"' not in body
