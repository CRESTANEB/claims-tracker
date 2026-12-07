import logging
import os
import time
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from flask import Flask, g, redirect, render_template, request, session, url_for
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from psycopg.rows import dict_row
from werkzeug.middleware.proxy_fix import ProxyFix

import auth
import db

app = Flask(__name__)

# Signs the session cookie. No default: an application that falls back to a
# built-in key signs sessions that anyone holding the source can forge.
app.secret_key = db._required("SECRET_KEY")

app.config.update(
    # Not readable from JavaScript, so a cross-site scripting bug cannot read
    # the session out of the cookie.
    SESSION_COOKIE_HTTPONLY=True,
    # Lax rather than Strict: Strict would drop the cookie when arriving from
    # an external link, logging the user out for no security gain here.
    SESSION_COOKIE_SAMESITE="Lax",
    # This deployment is plain HTTP, so Secure would make the cookie
    # undeliverable and nobody could log in. It is a setting rather than a
    # constant so that it goes on the moment TLS does. See docs/front-end.md.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "") == "true",
    PERMANENT_SESSION_LIFETIME=auth.SESSION_IDLE_LIMIT,
)

# Nginx serves the landing page at / and proxies the app under /app/. Trusting
# exactly one proxy hop makes url_for() emit /app/... links, and makes the
# access log and metrics show the real client IP instead of 127.0.0.1.
# Only safe because nothing but Nginx can reach the app port.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

log = logging.getLogger(__name__)

STATUSES = ("submitted", "approved", "rejected", "paid")

# The order the summary bar draws the statuses in: the path a claim actually
# takes, with the dead end last. Not the same as STATUSES, which is the set the
# validator accepts.
PIPELINE_ORDER = ("submitted", "approved", "paid", "rejected")

# A segment narrower than this cannot fit its own percentage, so the figure
# moves to the legend instead of being clipped.
LABEL_THRESHOLD_PERCENT = 8

# The only status moves the app will make. Anything else is a 400.
ALLOWED_MOVES = {
    "submitted": {"approved", "rejected"},
    "approved": {"paid"},
    "rejected": set(),
    "paid": set(),
}

# Must match the column widths in schema.sql, so a long value is a 400 and not
# a database error.
MAX_LENGTHS = {"facility": 120, "insurer": 80, "member_number": 30}

requests_total = Counter(
    "claims_http_requests_total",
    "HTTP requests handled",
    ["method", "endpoint", "status"],
)
request_duration = Histogram(
    "claims_http_request_duration_seconds",
    "Time spent handling a request",
    ["method", "endpoint"],
)
claims_by_status = Gauge(
    "claims_total",
    "Claims currently in each status",
    ["status"],
)


login_attempts = Counter(
    "claims_login_attempts_total",
    "Login attempts by outcome",
    ["result"],
)

# Open to the local network only: the Docker health check, Nginx and
# Prometheus all call these, and none of them can log in.
PUBLIC_ENDPOINTS = {"health", "metrics", "login", "static"}


@app.before_request
def start_timer():
    request.started_at = time.perf_counter()


@app.before_request
def load_user():
    """Put the signed-in user on `g`, and expire a session left idle too long."""
    if auth.session_expired():
        auth.end_session()
    g.user = auth.current_user()
    if g.user is not None:
        auth.touch_session()


@app.before_request
def check_csrf():
    """Reject any state-changing request without this session's token.

    Applied centrally rather than per view, so a new POST route is protected
    by default instead of only when somebody remembers to add it.
    """
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    if request.endpoint in PUBLIC_ENDPOINTS and request.endpoint != "login":
        return None
    # An anonymous request has no authority to abuse, and every route that
    # changes anything requires a signed-in user. Letting the login guard
    # answer first means someone whose session expired mid-form is sent to
    # the sign-in page, instead of a confusing "that form has expired".
    if g.get("user") is None and request.endpoint != "login":
        return None
    if auth.csrf_ok():
        return None
    log.warning("Rejected a %s to %s with a bad CSRF token",
                request.method, request.path)
    return render_template(
        "error.html",
        message="That form has expired. Go back, reload the page and try again.",
    ), 400


@app.context_processor
def template_helpers():
    """Everything the templates need to render the right things for this user."""
    return {
        "user": g.get("user"),
        "csrf_token": auth.csrf_token,
        # The UI hides what the user cannot do. The server still refuses it,
        # so hiding the button is tidiness, never the control itself.
        "can_decide": auth.may(*auth.MAY_DECIDE_CLAIMS),
    }


@app.errorhandler(403)
def forbidden(_error):
    return render_template(
        "error.html",
        message="Your account does not have permission to do that.",
    ), 403


@app.after_request
def record_metrics(response):
    # The scrape itself is not interesting traffic, and counting it would swamp
    # the real numbers.
    if request.endpoint == "metrics":
        return response
    endpoint = request.endpoint or "unknown"
    started_at = getattr(request, "started_at", None)
    if started_at is not None:
        request_duration.labels(request.method, endpoint).observe(
            time.perf_counter() - started_at
        )
    requests_total.labels(request.method, endpoint, response.status_code).inc()
    return response


@app.template_filter("kes")
def format_kes(value):
    return f"{value:,.2f}"


@app.template_filter("kes_short")
def format_kes_short(value):
    """Shorten a figure for the headline number, where 1,284,500.00 is noise."""
    amount = Decimal(value or 0)
    for cutoff, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if amount >= cutoff:
            # Two decimals so a column of these lines up (64.21K beside
            # 49.40K), but a round figure stays round: 1M, not 1.00M.
            short = f"{amount / cutoff:,.2f}"
            if short.endswith(".00"):
                short = short[:-3]
            return short + suffix
    return f"{amount:,.0f}"


def _summary(cur):
    """Counts and totals per status, over every claim regardless of filter.

    One grouped query rather than four counts, and deliberately unfiltered: the
    summary describes the whole book of claims, so it stays still while the
    table below it is filtered.
    """
    cur.execute(
        "SELECT status, count(*) AS n, coalesce(sum(amount_kes), 0) AS total "
        "FROM claims GROUP BY status"
    )
    rows = {row["status"]: row for row in cur.fetchall()}

    total_count = sum(row["n"] for row in rows.values())
    segments = []
    for status in PIPELINE_ORDER:
        row = rows.get(status)
        count = row["n"] if row else 0
        # A status with no claims draws no segment at all.
        if count == 0:
            segments.append({"status": status, "count": 0, "amount": Decimal(0),
                             "share": 0.0, "show_label": False})
            continue
        share = count * 100 / total_count
        segments.append({
            "status": status,
            "count": count,
            "amount": row["total"],
            "share": share,
            "show_label": share >= LABEL_THRESHOLD_PERCENT,
        })

    return {
        "segments": segments,
        "count": total_count,
        "amount": sum((row["total"] for row in rows.values()), Decimal(0)),
        "counts": {status: (rows[status]["n"] if status in rows else 0) for status in STATUSES},
    }


def _safe_next(target):
    """Only allow a redirect back to a path on this site.

    Without this check, /login?next=https://example.com would send the user
    somewhere else after a successful login, which is the standard way a
    login page gets used in a phishing attack.
    """
    if not target:
        return None
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/"):
        return None
    return target


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if g.user is not None:
            return redirect(url_for("list_claims"))
        return render_template("login.html", error=None, username="")

    # The CSRF check in before_request already ran. On the login page the
    # token comes from the session issued when the form was rendered.
    if not auth.csrf_ok():
        return render_template(
            "login.html", error="That form expired. Try again.", username=""
        ), 400

    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""

    user, reason = auth.attempt_login(username, password)

    if user is None:
        login_attempts.labels(reason).inc()
        if reason == "locked":
            message = (
                f"That account is locked after {auth.MAX_FAILED_LOGINS} failed "
                "attempts. Try again later."
            )
        else:
            # The same message for an unknown username and a wrong password,
            # so this page cannot be used to discover which accounts exist.
            message = "Incorrect username or password."
        return render_template("login.html", error=message, username=username), 401

    auth.start_session(user)
    login_attempts.labels("success").inc()
    log.info("Signed in: %r (%s)", user["username"], user["role"])

    return redirect(_safe_next(request.args.get("next")) or url_for("list_claims"))


@app.route("/logout", methods=["POST"])
def logout():
    auth.end_session()
    return redirect(url_for("login"))


@app.route("/")
@auth.login_required
def list_claims():
    status = request.args.get("status") or ""
    if status and status not in STATUSES:
        return render_template("error.html", message=f"Unknown status: {status}"), 400

    with db.connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if status:
                cur.execute(
                    "SELECT * FROM claims WHERE status = %s ORDER BY created_at DESC, id DESC",
                    (status,),
                )
            else:
                cur.execute("SELECT * FROM claims ORDER BY created_at DESC, id DESC")
            claims = cur.fetchall()
            summary = _summary(cur)

    return render_template(
        "index.html",
        claims=claims,
        statuses=STATUSES,
        selected=status,
        moves=ALLOWED_MOVES,
        summary=summary,
    )


@app.route("/claims/new")
@auth.login_required
def new_claim_form():
    return render_template("new.html", form={}, error=None)


@app.route("/claims", methods=["POST"])
@auth.role_required(*auth.MAY_CREATE_CLAIMS)
def create_claim():
    form = {key: (request.form.get(key) or "").strip() for key in
            ("facility", "insurer", "member_number", "amount_kes")}

    error = _validate(form)
    if error:
        return render_template("new.html", form=form, error=error), 400

    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO claims (facility, insurer, member_number, amount_kes, created_by) "
                "VALUES (%s, %s, %s, %s, %s)",
                (form["facility"], form["insurer"], form["member_number"],
                 Decimal(form["amount_kes"]), g.user["username"]),
            )
        conn.commit()

    # Redirect after POST so a browser refresh does not add the claim twice.
    return redirect(url_for("list_claims"))


def _validate(form):
    for field in ("facility", "insurer", "member_number", "amount_kes"):
        if not form[field]:
            return f"{field.replace('_', ' ').capitalize()} is required."

    for field, limit in MAX_LENGTHS.items():
        if len(form[field]) > limit:
            return f"{field.replace('_', ' ').capitalize()} must be {limit} characters or fewer."

    try:
        amount = Decimal(form["amount_kes"])
    except InvalidOperation:
        return "Amount must be a number."
    if not amount.is_finite() or amount <= 0:
        return "Amount must be greater than zero."
    if amount.as_tuple().exponent < -2:
        return "Amount can have at most two decimal places."
    if amount >= Decimal("10000000000"):
        return "Amount is too large."
    return None


@app.route("/claims/<int:claim_id>/status", methods=["POST"])
@auth.role_required(*auth.MAY_DECIDE_CLAIMS)
def change_status(claim_id):
    new_status = (request.form.get("status") or "").strip()
    if new_status not in STATUSES:
        return render_template("error.html", message=f"Unknown status: {new_status}"), 400

    with db.connect() as conn:
        with conn.cursor() as cur:
            # Lock the row so two people cannot both move the same claim.
            cur.execute("SELECT status FROM claims WHERE id = %s FOR UPDATE", (claim_id,))
            row = cur.fetchone()
            if row is None:
                return render_template("error.html", message=f"Claim {claim_id} not found."), 404

            current = row[0]
            if new_status not in ALLOWED_MOVES[current]:
                return render_template(
                    "error.html",
                    message=f"Cannot move claim {claim_id} from {current} to {new_status}.",
                ), 400

            cur.execute(
                "UPDATE claims SET status = %s, updated_at = now(), updated_by = %s "
                "WHERE id = %s",
                (new_status, g.user["username"], claim_id),
            )
        conn.commit()

    log.info("Claim %s moved %s -> %s by %r",
             claim_id, current, new_status, g.user["username"])

    return redirect(url_for("list_claims"))


@app.route("/health")
def health():
    try:
        with db.connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
    except Exception:
        log.exception("health check failed")
        return {"status": "db_down"}, 503
    return {"status": "ok"}, 200


@app.route("/metrics")
def metrics():
    try:
        with db.connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status, count(*) FROM claims GROUP BY status")
                counts = dict(cur.fetchall())
        # Report every status, so a status with no claims reads 0 rather than
        # disappearing from the metric.
        for status in STATUSES:
            claims_by_status.labels(status).set(counts.get(status, 0))
    except Exception:
        log.exception("could not refresh claim counts")

    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


try:
    db.init_db()
except Exception:
    # Starting without a database is allowed, so /health can report db_down
    # instead of the container failing to start.
    log.exception("database setup failed at startup")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=True)
