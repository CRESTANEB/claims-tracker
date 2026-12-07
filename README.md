# Claims Tracker

A small web app where clinic staff record insurance claims and move each one
through a fixed status flow. Built for the Savannah Informatics DevOps
take-home assessment.

**All data is synthetic.** The facilities, insurers and member numbers in the
seed data are invented. No real patient, member or facility information is used.

---

## Start here

**Live system:** http://13.63.25.252/ — the application is at
[`/app/`](http://13.63.25.252/app/)

| Role | Username | Password |
| --- | --- | --- |
| Manager | `manager` | `be1c89a4f4b4250c` |
| Clerk | `clerk` | `a14ce07212000171` |

These are demonstration accounts on an instance holding only synthetic data.
See [Signing in](#signing-in) for how they are generated and what is
deliberately traded away.

### Where each task is

**Approach and challenges for every task, in one place:**
[`docs/approach-and-challenges.md`](docs/approach-and-challenges.md) — what was
built, what was deliberately left out, one decision per task with the
alternative that was rejected, and what went wrong with its cause.

| Task | Deliverable | Where to look |
| --- | --- | --- |
| 1 — Version control | This repository | The commit history; `.gitignore` is the first commit |
| 2 — Containerization | [`Dockerfile`](Dockerfile), [`docker-compose.yml`](docker-compose.yml) | [Containers](#containers) below |
| 3 — Cloud infrastructure | [`infra/`](infra/) | [Cloud infrastructure](#cloud-infrastructure) below |
| 4 — Cloud storage | [`infra/storage.tf`](infra/storage.tf) | [`docs/task-04-storage.md`](docs/task-04-storage.md) |
| 5 — Infrastructure as code | [`infra/`](infra/) | [`docs/task-05-iac.md`](docs/task-05-iac.md) |
| 6 — CI/CD | [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) | [`docs/task-06-pipeline.md`](docs/task-06-pipeline.md) |
| 7 — SRE | [`monitoring/`](monitoring/) | [`docs/task-07-sre.md`](docs/task-07-sre.md) and [`docs/runbook.md`](docs/runbook.md) |
| Bonus — KVM | — | [`docs/bonus-kvm.md`](docs/bonus-kvm.md) |
| AI declaration | — | [`docs/ai-reflection.md`](docs/ai-reflection.md) and [`docs/ai-usage.md`](docs/ai-usage.md) |

### How to reach everything

| What | Where | Access |
| --- | --- | --- |
| Landing page | http://13.63.25.252/ | Open |
| The application | http://13.63.25.252/app/ | Sign in with the accounts above |
| Health check | http://13.63.25.252/health | Open — returns `{"status":"ok"}` |
| Pipeline runs | [Actions](https://github.com/CRESTANEB/claims-tracker/actions) | GitHub |
| Grafana | http://13.63.25.252/grafana/ | Its own login, below |
| Prometheus | http://13.63.25.252/prometheus/ | Basic auth, below |
| Alertmanager | http://13.63.25.252/alertmanager/ | Basic auth, below |
| Application metrics | `/metrics` on the app container | Not proxied by Nginx, deliberately |

**Monitoring credentials**

| For | Username | Password |
| --- | --- | --- |
| Prometheus and Alertmanager | `viewer` | `cc200e65b97a6239` |
| Grafana | `admin` | `33006be812f0993c2da6a019830d06f58c229b201de584fa` |

No extra port is open for any of this. Everything is served through Nginx on
port 80, and the security group still allows only 80 and 22.

The three are **not** protected the same way, because they do not carry the
same risk:

- **Grafana** has its own login, so it is published as it is.
- **Prometheus** has no authentication of any kind. Anyone who reaches it
  reads every metric and every alert rule.
- **Alertmanager** has none either, and silencing an alert is a *write*, not
  a read. An unauthenticated Alertmanager on the internet lets a stranger
  switch the monitoring off.

So the two with no authentication sit behind HTTP basic auth in Nginx. That is
the control they are missing, not an extra one. Prometheus also runs with
`--web.enable-lifecycle`, which serves `/-/quit`; the whole `/-/` tree is
refused at the proxy regardless of credentials, so a leaked password still
cannot shut Prometheus down.

**This is a deliberate relaxation for assessment.** The original design kept
all three unreachable and required an SSH tunnel, which is the right default
and useless to anyone without a key. The tunnel still works and is documented
in [Monitoring](#monitoring) and [`docs/runbook.md`](docs/runbook.md). Basic
auth over plain HTTP sends the password in clear text — the same limitation as
the application login, and acceptable only because every account here guards
synthetic data.

### At a glance

| | |
| --- | --- |
| Tests | 85, run in CI before any deployment |
| Infrastructure | 40 Terraform-managed resources, `eu-north-1` |
| Deployment | GitHub Actions → OIDC → S3 → SSM Run Command. No AWS keys, no open SSH to GitHub |
| Monitoring | Prometheus, Alertmanager, Grafana, node-exporter, plus CloudWatch alarms outside the instance |
| Open ports | 80 from anywhere, 22 from one address. Nothing else |
| Time spent | About 15 hours across two sessions, 4 and 7 December |

---

## What it does

- Sign in as one of two roles, a clerk or a manager
- List claims, newest first, with an optional status filter
- Add a claim through a form, with validation
- Move a claim along the allowed status path
- Report its own health and metrics for monitoring

## Signing in

The application requires a sign-in. There are two roles:

| Role | May record a claim | May approve, reject or mark paid |
| --- | --- | --- |
| `clerk` | yes | no |
| `manager` | yes | yes |

A clerk is offered no status buttons at all, and the server returns 403 if one
is submitted anyway. Hiding the button is tidiness; the check on the route is
the control.

Every claim records who created it and who last moved it, shown under the
created date.

### Getting in

Account passwords are **not in this repository**. They are written to
`/opt/claims-tracker/.env` on the instance, which is root-owned and mode 600.

- **Locally:** `.env` is generated the first time you run the stack. Read the
  values back with `grep -E '^(CLERK|MANAGER)_PASSWORD=' .env`.
- **On the deployed instance:** if the GitHub secrets `DEMO_CLERK_PASSWORD`
  and `DEMO_MANAGER_PASSWORD` are set, the deploy uses them. If they are not,
  a random password is generated and has to be read off the box:

  ```bash
  sudo grep -E '^(CLERK|MANAGER)_PASSWORD=' /opt/claims-tracker/.env
  ```

### Demonstration accounts

The credentials are in [Start here](#start-here) at the top of this file.

They are demonstration accounts on an instance holding nothing but synthetic
data, and they are published deliberately so that anyone assessing this can
open it.

**No password is in this repository or in the pipeline.** The deploy generates
both on the instance on first run and writes them to `/opt/claims-tracker/.env`,
which is root-owned and mode 600. They are read off the box once and pasted
into the table above by hand. The session signing key and the database
password are generated the same way and are never published at all.

To read them, without opening port 22 and without connecting to the instance:

```bash
CID=$(aws ssm send-command \
  --instance-ids "$INSTANCE_ID" \
  --document-name AWS-RunShellScript \
  --parameters commands='["grep -E \"^(CLERK|MANAGER)_(USERNAME|PASSWORD)=\" /opt/claims-tracker/.env"]' \
  --query Command.CommandId --output text --profile crestaneb --region eu-north-1)

aws ssm get-command-invocation --command-id "$CID" --instance-id "$INSTANCE_ID" \
  --query StandardOutputContent --output text --profile crestaneb --region eu-north-1
```

Note that this leaves the passwords in the SSM command history, where they are
readable in the console for 30 days. That is acceptable for demonstration
accounts and would not be for anything else.

### Changing one

Set `DEMO_CLERK_PASSWORD` or `DEMO_MANAGER_PASSWORD` as a GitHub Actions
secret and redeploy. Nothing supplied means the generated password is kept.

The configured password always wins over whatever is stored, so a password is
changed by redeploying rather than by connecting to the database. The cost of
that is set out in [`docs/front-end.md`](docs/front-end.md): a restart puts
back whatever the configuration says, so configuration is the only place a
password can be changed. That is the right trade for two bootstrap accounts
and the wrong one for real users, who would need accounts managed in the
application rather than supplied to it.

### Known limitations, stated deliberately

- **The site is served over plain HTTP.** There is no certificate, so a
  password typed into the sign-in page travels unencrypted. The session cookie
  is therefore not marked `Secure`, because a `Secure` cookie is never sent
  back over HTTP and nobody could sign in at all. `SESSION_COOKIE_SECURE`
  exists as a setting and should be switched on the moment TLS is added. This
  is acceptable for a graded demonstration holding synthetic data and would
  not be acceptable for anything else.
- **Publishing demonstration credentials** is a trade made so the application
  can actually be opened and assessed. The session signing key and the
  database password are generated on the instance and are not published.
- There is no password change, no password reset and no user management
  screen. Accounts are created once from the environment and are never
  overwritten by a restart.

### What protects a session

- Passwords stored as Werkzeug scrypt hashes, never in plain text.
- Five failed attempts lock an account for fifteen minutes. The counter lives
  in the database rather than in process memory, because Gunicorn runs several
  workers and a per-worker counter would multiply the allowed attempts.
- The same message for an unknown username and a wrong password, so the page
  cannot be used to discover which accounts exist, and a matching hash
  computation on the unknown-username path so the response time does not give
  it away either.
- A CSRF token tied to the session on every state-changing request, checked
  centrally so a new route is covered by default.
- `HttpOnly` and `SameSite=Lax` on the session cookie, an eight-hour idle
  timeout, and a fresh token issued on each sign-in.
- `next=` after sign-in is restricted to paths on this site, so the login page
  cannot be used to bounce someone to another domain.


## Status flow

```
submitted ──> approved ──> paid
    │
    └──────> rejected
```

`rejected` and `paid` are final. Any other move returns HTTP 400.

## Stack

| Part | Tool |
| --- | --- |
| Language | Python 3.12 |
| Web framework | Flask |
| App server | Gunicorn |
| Database | PostgreSQL 16 |
| Database access | psycopg (plain SQL, no ORM) |
| Templates | Jinja2 |
| Metrics | prometheus_client |

## Routes

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/login` | Sign-in form. The only page reachable without an account. |
| POST | `/login` | Sign in. 401 on a bad password or a locked account. |
| POST | `/logout` | Sign out. A POST, so it cannot be triggered by a link or an image. |
| GET | `/` | List claims, newest first. `?status=` filters by status. Requires sign-in. |
| GET | `/claims/new` | Add-claim form. Requires sign-in. |
| POST | `/claims` | Save a claim. Rejects empty fields and a non-positive amount with 400. Any role. |
| POST | `/claims/<id>/status` | Move a claim to a new status. **Manager only**, 403 otherwise. 400 if the move is not allowed, 404 if the claim does not exist. |
| GET | `/health` | `SELECT 1` against the database. 200 `{"status":"ok"}` or 503 `{"status":"db_down"}`. |
| GET | `/metrics` | Prometheus metrics. |

## Metrics exposed

| Metric | Type | Labels |
| --- | --- | --- |
| `claims_http_requests_total` | counter | `method`, `endpoint`, `status` |
| `claims_http_request_duration_seconds` | histogram | `method`, `endpoint` |
| `claims_total` | gauge | `status` |

Requests to `/metrics` are not counted, so the scrape does not drown out real
traffic.

## Environment variables

Every setting comes from the environment. See [`.env.example`](.env.example).

| Variable | Required | Meaning |
| --- | --- | --- |
| `DB_HOST` | yes | Database host |
| `DB_PORT` | no (default `5432`) | Database port |
| `DB_NAME` | yes | Database name |
| `DB_USER` | yes | Database user |
| `DB_PASSWORD` | yes | Database password |
| `SECRET_KEY` | yes | Signs the session cookie. No fallback: the app refuses to start without it. |
| `CLERK_USERNAME` | no (default `clerk`) | Username for the clerk account |
| `CLERK_PASSWORD` | no | Password for the clerk account. Without it that account is not created. |
| `MANAGER_USERNAME` | no (default `manager`) | Username for the manager account |
| `MANAGER_PASSWORD` | no | Password for the manager account. Without it that account is not created. |
| `SESSION_COOKIE_SECURE` | no (default `false`) | Set to `true` only when served over HTTPS |
| `APP_PORT` | no (default `8000`) | Port the app listens on |

## Database

One table, `claims`, created from [`app/schema.sql`](app/schema.sql) on
startup. If the table is empty it is filled from
[`app/seed.sql`](app/seed.sql) with nine synthetic claims.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `SERIAL` | primary key |
| `facility` | `VARCHAR(120)` | not null |
| `insurer` | `VARCHAR(80)` | not null |
| `member_number` | `VARCHAR(30)` | not null |
| `amount_kes` | `NUMERIC(12,2)` | not null, `CHECK > 0` |
| `status` | `VARCHAR(10)` | not null, default `submitted`, `CHECK` in the four statuses |
| `created_at` | `TIMESTAMPTZ` | default `now()` |
| `updated_at` | `TIMESTAMPTZ` | default `now()`, set on each status change |

Indexed on `status`, because that is the column the list filters on.

## Running it locally

Requires Docker with Compose v2. Nothing else — no local Python.

```bash
cp .env.example .env     # then edit .env and set DB_PASSWORD
docker compose up -d --build
```

Compose starts two containers and waits for the database to accept connections
before starting the app. Open http://localhost:8000 (or whatever `APP_PORT` you
set).

```bash
docker compose ps        # both should read "healthy"
docker compose logs -f app
docker compose down      # stop, keep the data
docker compose down -v   # stop and delete the data volume
```

## Containers

| | Image | Published | Notes |
| --- | --- | --- | --- |
| `app` | built from `Dockerfile` | `127.0.0.1:${APP_PORT}` → `8000` | runs as `appuser` (uid 10001) |
| `db` | `postgres:16-alpine` | **nothing** | reachable only from `app` over the Compose network |

Database files live in the `db-data` named volume, so they survive
`docker compose down`.

**The app is published on `127.0.0.1` only, not `0.0.0.0`.** On the EC2 box
Nginx runs on the host and proxies to it, so the container is never reachable
from the internet directly — only through Nginx. Change this to `0.0.0.0` and
the app is exposed on the public IP on port 8000, bypassing Nginx and any rate
limiting or TLS in front of it.

**Postgres has no `ports:` section at all**, so it is not published to the host
or the internet. The app reaches it by the service name `db` on the private
Compose network. Add a `ports:` entry and the database becomes reachable from
the host, and on a cloud VM potentially from the internet.

## Cloud infrastructure

Terraform in [`infra/`](infra/) builds the whole stack in **eu-north-1**:
VPC, public subnet, internet gateway, route table, security group, an Ubuntu
24.04 `t3.micro` instance, a key pair and an Elastic IP. Cloud-init installs
Docker and Nginx, writes a custom landing page and configures the proxy.

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # then edit it
terraform init
terraform plan
terraform apply
```

`terraform.tfvars` needs your AWS profile, the account ID, your public IP as a
`/32` and the path to an SSH public key. It is git-ignored.

### What is open, and what is not

| Port | Source | Why |
| --- | --- | --- |
| 80 | `0.0.0.0/0` | public web traffic to Nginx |
| 22 | your IP only, as a `/32` | administration. Terraform refuses `0.0.0.0/0` here |
| 8000 | **nothing** | the app listens on the instance loopback; only Nginx reaches it |
| 5432 | **nothing** | Postgres stays inside the Docker network |

The security group is the firewall. There is no `ufw` on the instance: Docker
writes its own iptables rules and routinely bypasses `ufw`, so a host firewall
would give a false sense of safety next to a security group that actually
governs the traffic.

### URLs

| Path | What it serves |
| --- | --- |
| `/` | the custom landing page, served by Nginx from disk |
| `/app/` | the application, proxied to `127.0.0.1:8000` |
| `/health` | the application health check, proxied |
| `/metrics` | **not proxied** — returns 404. Prometheus scrapes it over loopback instead |

`/app/` and `/health` return a custom "Application not available" page until
the Task 6 pipeline has deployed the app.

### Cloud storage

A private S3 bucket is created by the same stack, for database backups and
(from Task 6) build artifacts. Block Public Access is on, ACLs are switched
off entirely, objects are encrypted with SSE-S3, versioning is on, and a
bucket policy refuses any request that is not over TLS. Files are shared with
presigned URLs, never by making an object public.

See [`docs/task-04-storage.md`](docs/task-04-storage.md) for the commands and
how the access control was verified.

### Other settings worth knowing

- **IMDSv2 is required.** IMDSv1 returns 401. Without this, a server-side
  request forgery bug in the app could read the instance's credentials with a
  plain GET.
- **The root volume is encrypted**, gp3, 20 GB.
- **No auto-assigned public IP** on the subnet; the Elastic IP is the only
  public address, so it cannot change when the instance stops.
- Cloud-init runs **once, on first boot**. To change it, replace the instance:
  `terraform apply -replace=aws_instance.app`.

## Repository layout

```
claims-tracker/
├── app/
│   ├── app.py            # routes and request handling
│   ├── db.py             # database connection and startup setup
│   ├── schema.sql        # claims table
│   ├── seed.sql          # synthetic sample claims
│   ├── templates/        # Jinja2 pages
│   └── requirements.txt
├── Dockerfile            # app image, runs as a non-root user
├── docker-compose.yml    # app + postgres for local use
├── .dockerignore         # keeps secrets out of the build context
├── .env.example          # settings template, placeholder values only
├── infra/                # Terraform: VPC, subnet, security group, EC2, EIP
│   └── cloud-init/       # first-boot script: Docker, Nginx, landing page
├── docs/                 # task notes, AI usage log, runbook
└── README.md
```

Later tasks add `.github/workflows/` (Task 6), `monitoring/` (Task 7) and
`kvm/` (bonus).

## Tests

```bash
pip install -r app/requirements.txt -r requirements-dev.txt
DB_HOST=localhost DB_PORT=5432 DB_NAME=claims DB_USER=claims_app \
  DB_PASSWORD=... pytest tests -q
```

82 tests: the status rules, every validation rejection, the status filter, the
summary figures, the static assets, and in `tests/test_auth.py` the sign-in
flow, the role boundary, account lockout and CSRF.

Each test starts from the same nine seed rows and with both accounts unlocked,
so the suite can be run repeatedly and in any order.

**The suite uses its own database.** `conftest.py` appends `_test` to whatever
`DB_NAME` it is given and creates that database if it is missing. It used to
truncate the configured database directly, which locally is the same one the
development app serves — so running the tests deleted any claim entered by
hand, and the claim looked as though it had never saved. The suffix is applied
in code rather than left to whoever runs the command, so the tests cannot
reach live data even when run with a production `.env` sourced into the shell.

## Deployment

Pushing to `main` runs [the pipeline](.github/workflows/deploy.yml): tests,
builds the image, stores it in S3 and deploys it to the instance with SSM Run
Command. GitHub authenticates to AWS with OIDC — the repository holds **no AWS
credentials**, and port 22 is never opened to GitHub.

See [`docs/task-06-pipeline.md`](docs/task-06-pipeline.md).

## Documentation

- [`docs/task-04-storage.md`](docs/task-04-storage.md) — cloud storage
- [`docs/task-05-iac.md`](docs/task-05-iac.md) — infrastructure as code
- [`docs/task-06-pipeline.md`](docs/task-06-pipeline.md) — CI/CD pipeline
- [`docs/task-07-sre.md`](docs/task-07-sre.md) — monitoring and alerting
- [`docs/front-end.md`](docs/front-end.md) — interface, colour choices, progressive enhancement
- [`docs/runbook.md`](docs/runbook.md) — incident response
- [`docs/ai-usage.md`](docs/ai-usage.md) — what AI was used for, per task
- [`docs/ai-reflection.md`](docs/ai-reflection.md) — the six reflection questions

## Monitoring

Prometheus, Grafana, Alertmanager and node-exporter run on the instance, each
**bound to `127.0.0.1` only**. The security group has no rule for any of their
ports. They are published through Nginx on port 80 instead, which is what
allows them to be protected: Grafana by its own login, Prometheus and
Alertmanager by basic auth, since neither has any authentication of its own.

- Grafana — http://13.63.25.252/grafana/ (`admin`; password in
  [Start here](#start-here))
- Prometheus — http://13.63.25.252/prometheus/ (`viewer` / `cc200e65b97a6239`)
- Alertmanager — http://13.63.25.252/alertmanager/ (same credentials)

```bash
sudo grep ^GRAFANA_PASSWORD= /opt/claims-tracker/.env
```

The SSH tunnel still works and is the route to use if Nginx is the thing that
is broken:

```bash
ssh -i ~/.ssh/claims-tracker \
  -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 -L 3000:127.0.0.1:3000 \
  ubuntu@13.63.25.252
```

Through the tunnel, **keep the prefix**: Prometheus is at
`http://localhost:9090/prometheus/` and Alertmanager at
`http://localhost:9093/alertmanager/`. Nginx does not add the prefix — the
services are configured to serve under it with `--web.route-prefix`, so it
applies on the loopback port too. Grafana is the same, at
`http://localhost:3000/grafana/`.

Eight alert rules cover availability, error rate and latency, and disk and
memory capacity. Because the monitoring runs on the box it watches, CloudWatch
alarms evaluated by AWS act as an off-instance backstop for the case where the
instance itself dies.

See [`docs/task-07-sre.md`](docs/task-07-sre.md) and
[`docs/runbook.md`](docs/runbook.md).
