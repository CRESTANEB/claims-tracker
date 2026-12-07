# Claims Tracker

A small web app where clinic staff record insurance claims and move each one
through a fixed status flow. Built for the Savannah Informatics DevOps
take-home assessment.

**All data is synthetic.** The facilities, insurers and member numbers in the
seed data are invented. No real patient, member or facility information is used.

## What it does

- List claims, newest first, with an optional status filter
- Add a claim through a form, with validation
- Move a claim along the allowed status path
- Report its own health and metrics for monitoring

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
| GET | `/` | List claims, newest first. `?status=` filters by status. |
| GET | `/claims/new` | Add-claim form. |
| POST | `/claims` | Save a claim. Rejects empty fields and a non-positive amount with 400. |
| POST | `/claims/<id>/status` | Move a claim to a new status. 400 if the move is not allowed, 404 if the claim does not exist. |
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

41 tests covering the status rules, every validation rejection, the status
filter, and the metrics endpoint. Each test starts from the same nine seed
rows, so the suite can be run repeatedly.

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

## Monitoring

Prometheus, Grafana, Alertmanager and node-exporter run on the instance,
**bound to `127.0.0.1` only**. Nothing is reachable from the internet and the
security group has no rule for any of them.

```bash
ssh -i ~/.ssh/claims-tracker \
  -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 -L 3000:127.0.0.1:3000 \
  ubuntu@<elastic-ip>
```

Grafana at http://localhost:3000, Prometheus at http://localhost:9090,
Alertmanager at http://localhost:9093. The Grafana password is generated on
the instance: `sudo grep ^GRAFANA_PASSWORD= /opt/claims-tracker/.env`.

Eight alert rules cover availability, error rate and latency, and disk and
memory capacity. Because the monitoring runs on the box it watches, CloudWatch
alarms evaluated by AWS act as an off-instance backstop for the case where the
instance itself dies.

See [`docs/task-07-sre.md`](docs/task-07-sre.md) and
[`docs/runbook.md`](docs/runbook.md).
