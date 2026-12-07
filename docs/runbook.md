# Incident response runbook

Operational procedures for the Claims Tracker deployment. Written to be
followed under pressure: every command here has been run against this system,
and the paths and names are the real ones.

**The system in one paragraph.** A single `t3.small` EC2 instance in
`eu-north-1` holds everything: Nginx on port 80 on the host, and seven
containers — the Flask application, PostgreSQL, Prometheus, Alertmanager,
Grafana, node-exporter and a webhook sink. The application and the database
are bound to `127.0.0.1`, so Nginx is the only route in from outside. The
claims live in a Docker named volume on the instance's root disk. There is no
replica and no standby: this is a single point of failure by design, and the
recovery procedures below assume that.

## Roles and communication

This deployment is operated by one person. That is a fact about it, not an
omission, and it shapes everything below: there is nobody to hand over to, so
procedures favour restoring service quickly over preserving state for someone
else to examine.

| Question | Answer |
| --- | --- |
| Who is on call | The single operator |
| How they are reached | Email to the address subscribed to the `claims-tracker-alerts` SNS topic |
| Where incident notes go | The incident log at the bottom of this file |
| Who decides to roll back | The operator, without needing approval |

**What counts as an incident:** anything where claims cannot be recorded or
viewed, or where data may have been lost. Everything else — a slow page, a
disk at 80%, a failed deploy that rolled back cleanly — is work for the next
working day, not an incident.

## Severity levels

| Severity | User impact | Example here | Start work within | Who is told |
| --- | --- | --- | --- | --- |
| **SEV1** | Nobody can use the system, or data may be lost | `ApplicationDown`, `HostDown`, `DatabaseUnreachable`, `DiskAlmostFull` | Immediately, including out of hours | Operator, by email from SNS and Alertmanager |
| **SEV2** | The system works but is degraded or visibly failing for some requests | `HighErrorRate`, `HighLatency` | Same working day | Operator, by email |
| **SEV3** | No user impact yet, but it will become one if ignored | `DiskFillingUp`, `MemoryPressure` | Next working day | Operator, by email |

Only SEV1 justifies being woken. That is why the four SEV1 conditions are the
`critical` alerts in
[`alerts.yml`](../monitoring/prometheus/alerts.yml) and route to
Alertmanager's `critical` receiver, which waits 10 seconds rather than 30 and
repeats hourly rather than every four hours.

**Severity is about impact, not about which component broke.** A database
container that has stopped while the application still serves cached pages is
still SEV1, because claims cannot be recorded.

## General procedure

Follow these in order, whatever the alert.

### 1. Confirm it is real

Before anything else, check from outside the box. Monitoring can fail in ways
that look like an outage.

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://13.63.25.252/health
curl -s http://13.63.25.252/health
```

`200` with `{"status":"ok"}` means the application and the database are both
answering, and the alert is about something narrower than it appears — go to
the specific alert section. No response at all means the instance or Nginx is
gone, and this is SEV1.

Cross-check against something that does not depend on the instance: the three
CloudWatch alarms watch the hypervisor and run entirely outside it, so they
still report when the box is unreachable.

```bash
aws cloudwatch describe-alarms --profile crestaneb --region eu-north-1 \
  --query 'MetricAlarms[].{Name:AlarmName,State:StateValue}' --output table
```

### 2. Classify it

Use the table above. Write the severity down before acting — it decides
whether this is worth doing at 3am and whether a postmortem is required.

### 3. Get onto the instance

**Use SSM, not SSH.** It needs no open port, works when the security group
rule no longer matches the current address, and is how the deploy already
reaches the box.

```bash
aws ssm start-session --target i-0ec2d42fe3c350a74 \
  --profile crestaneb --region eu-north-1
```

SSH is the fallback, and only works from the one address in the security group:

```bash
ssh -i ~/.ssh/claims-tracker ubuntu@13.63.25.252
```

If SSM fails *and* SSH fails but the CloudWatch status checks are `OK`, the
instance is running and the network path is the problem — check the security
group before assuming the host is broken.

### 4. Stop the bleeding before diagnosing

Restoring service comes before understanding. Diagnosis can continue
afterwards from the logs, which survive a restart.

The safe immediate action, in order of increasing disruption:

```bash
cd /opt/claims-tracker

# a) restart just the application
sudo docker compose restart app

# b) restart everything
sudo docker compose up -d

# c) roll back to the previous image
sudo docker images claims-tracker --format '{{.Tag}}'
sudo sed -i 's|^APP_IMAGE=.*|APP_IMAGE=claims-tracker:<previous-tag>|' .env
sudo docker compose up -d
```

**(a) and (b) do not touch data.** The claims are in the `db-data` volume and
survive any container restart. Only `docker compose down -v` destroys them,
and that command should never be run on this instance.

### 5. Diagnose

```bash
cd /opt/claims-tracker
sudo docker compose ps                     # what is up, and healthy
sudo docker compose logs --tail 100 app    # application
sudo docker compose logs --tail 50 db      # database
sudo journalctl -u nginx --no-pager -n 50  # the proxy
df -h /                                    # disk
free -m                                    # memory
```

### 6. Confirm recovery

An incident is not over because a container is running. Check the thing the
user cares about:

```bash
curl -s http://13.63.25.252/health                       # 200 and ok
curl -s -o /dev/null -w '%{http_code}\n' http://13.63.25.252/app/login
```

Then confirm the alert has cleared rather than assuming it has. Through the
Prometheus at http://13.63.25.252/prometheus/alerts should show no firing
alerts, and Alertmanager at http://13.63.25.252/alertmanager/ should be empty.

### 7. Escalate

With a single operator there is nobody to escalate to, so escalation here
means changing approach rather than changing person:

- **Cannot reach the instance at all by SSM or SSH, and CloudWatch says the
  system status check is failing** — this is AWS-side. Stop trying to fix it
  and stop/start the instance, which migrates it to different hardware. The
  Elastic IP and the EBS volume both survive.
- **The data is gone or corrupt** — stop. Do not restart anything else; each
  restart reduces what is recoverable. There is no backup of the claims
  volume, which is the single biggest weakness in this deployment and is
  recorded as such below.
- **Two attempts at the same fix have failed** — stop repeating it and
  re-read the logs from the beginning of the incident.

### 8. Close it

Service is restored, the alert has cleared in Alertmanager, and `/health`
has returned 200 for five consecutive minutes. Add a row to the incident log
at the bottom of this file.

**A postmortem is required for any SEV1, and for any incident where data was
lost or the cause is still unknown after service was restored.** A SEV2 or
SEV3 that was understood and fixed does not need one.

## Per-alert procedures

The headings below are linked from the alert annotations in
[`alerts.yml`](../monitoring/prometheus/alerts.yml), so the names must not
change.

### ApplicationDown

`up{job="claims-app"} == 0` for 2 minutes. **SEV1.**

Prometheus cannot scrape the application at all. Users are seeing a 502 from
Nginx, which serves the custom `unavailable.html` page rather than an Nginx
error. Nothing can be recorded or viewed.

```bash
cd /opt/claims-tracker
sudo docker compose ps app
sudo docker compose logs --tail 100 app
```

Most likely causes, in the order they actually occur here:

1. **The container exited.** Usually out of memory — this box has about 2 GB
   and the full stack has been measured close to its limit. `docker compose
   ps` shows it missing or restarting; `free -m` confirms.
2. **A bad deploy.** Check `sudo grep ^APP_IMAGE= .env` against the intended
   commit. The deploy rolls back automatically when a new version fails its
   health check, so a deployment that got this far usually passed — but a
   version that starts and then dies later will not have been caught.
3. **The application cannot reach the database at startup.** It is written to
   start anyway and report `db_down`, so this presents as `DatabaseUnreachable`
   rather than here. If both fire, treat it as a database problem.

Fix: `sudo docker compose up -d app`, then roll back if it will not stay up.

Confirm: `curl -s http://13.63.25.252/health` returns `{"status":"ok"}`, and
the alert clears within two minutes.

### HostDown

`up{job="node"} == 0` for 2 minutes. **SEV1.**

node-exporter is not reporting. Either the whole instance is gone, or just
that container.

Check `ApplicationDown` first — if the application is also down, the instance
is the problem, not the exporter. If the application is fine, this is a
monitoring fault and not a user-facing incident: it downgrades to SEV3, but
fix it promptly because it blinds the disk and memory alerts.

```bash
aws cloudwatch describe-alarms --profile crestaneb --region eu-north-1 \
  --alarm-names claims-tracker-instance-status-failed \
                claims-tracker-system-status-failed \
  --query 'MetricAlarms[].{Name:AlarmName,State:StateValue}' --output table
```

Both `OK` means the instance is alive and this is container-level:
`sudo docker compose up -d node-exporter`.

`ALARM` on the **system** check means AWS-side hardware. Stop and start the
instance. `ALARM` on the **instance** check means the operating system is
unhealthy — reboot it.

### DatabaseUnreachable

`absent(claims_total) == 1` for 3 minutes. **SEV1.**

The application is answering but cannot read from PostgreSQL. Users can load
the page and will see an error instead of claims. Nothing can be saved.

**Why the expression looks odd:** `up` stays 1 here, because the application
answers `/metrics` perfectly well without a database. The absence of the
`claims_total` metric is the signal. An alert built on `up` would never fire
for this.

```bash
cd /opt/claims-tracker
sudo docker compose ps db
sudo docker compose logs --tail 50 db
curl -s http://13.63.25.252/health     # expect {"status":"db_down"}, 503
```

Most likely causes:

1. **The database container stopped or is unhealthy.** `docker compose ps`
   shows it. Start it: `sudo docker compose up -d db`.
2. **The disk is full**, so PostgreSQL cannot write. Check `df -h /` — if this
   is the cause, `DiskAlmostFull` will be firing too. Fix the disk first;
   the database recovers on its own once there is space.
3. **The application started before the database was ready** and is holding
   broken connections. `sudo docker compose restart app`.

Confirm: `/health` returns 200 `ok`, and `claims_total` reappears at
http://13.63.25.252/prometheus/graph?g0.expr=claims_total

### HighErrorRate

More than 5% of requests failing, for 5 minutes. **SEV2.**

The system works for most people and fails for some. Find out which endpoint
before changing anything.

In Prometheus at http://13.63.25.252/prometheus/ :

```
sum by (endpoint, status) (rate(claims_http_requests_total{status=~"5.."}[5m]))
```

- **Concentrated on one endpoint** — a code problem in the current release.
  Check `APP_IMAGE` against what changed, and roll back if it correlates.
- **Spread across every endpoint** — infrastructure. Check the database and
  the disk; this is usually `DatabaseUnreachable` arriving early.
- **4xx rather than 5xx** — not an incident. Validation rejections and a
  wrong password are 400 and 401 and are the system working correctly.

### HighLatency

p95 above 1 second for 10 minutes. **SEV2.**

```bash
free -m          # memory pressure causes this more often than load does
df -h /
sudo docker stats --no-stream
```

On a 2 vCPU box with two Gunicorn workers, sustained latency is usually
resource exhaustion rather than slow queries — the dataset is small and every
query is indexed on the columns it filters. Check `MemoryPressure` and
`DiskFillingUp`; if either is firing, fix that instead and the latency
follows.

If resources are fine, look for a request that is genuinely slow rather than a
system that is uniformly slow:

```
histogram_quantile(0.95, sum by (le, endpoint) (rate(claims_http_request_duration_seconds_bucket[5m])))
```

### DiskFillingUp

Less than 15% free on `/`, for 10 minutes. **SEV3.**

Not yet an incident. Deal with it before it becomes `DiskAlmostFull`, which
is.

```bash
df -h /
sudo du -xh --max-depth=1 / 2>/dev/null | sort -h | tail -10
sudo docker system df
```

The usual culprit is accumulated Docker images. The deploy already prunes
images older than 24 hours, so this normally means many deploys in a short
period:

```bash
sudo docker image prune -af --filter 'until=24h'
sudo journalctl --vacuum-time=7d
```

Never prune volumes. `db-data` holds every claim.

### DiskAlmostFull

Less than 5% free on `/`, for 5 minutes. **SEV1.**

PostgreSQL stops accepting writes when it cannot write, and the application
starts failing. This becomes data loss if it is left.

Act first, investigate second:

```bash
sudo docker image prune -af          # no --filter: reclaim everything now
sudo journalctl --vacuum-size=100M
df -h /
```

If that does not free enough, the volume needs growing: increase
`root_volume_gb` in [`infra/variables.tf`](../infra/variables.tf), apply, then
grow the filesystem to match. The device names are confirmed on this
instance — the root filesystem is `nvme0n1p1` on `nvme0n1`:

```bash
sudo growpart /dev/nvme0n1 1
sudo resize2fs /dev/nvme0n1p1
df -h /
```

Growing an EBS volume needs no restart and loses no data. Note that it cannot
be undone: EBS volumes grow and never shrink.

Confirm the database recovered: `curl -s http://13.63.25.252/health`.

### MemoryPressure

Less than 10% memory available for 10 minutes. **SEV3**, but watch it —
this box has been close to its limit before.

```bash
free -m
sudo docker stats --no-stream
```

The container memory limits in `docker-compose.prod.yml` exist precisely so
that one component cannot starve the others: Grafana 384m, Prometheus 320m,
Alertmanager 96m, node-exporter 96m, alert-sink 32m. If one is consistently at
its limit, raise that limit rather than removing all of them.

**Known history:** the instance was originally `t3.micro` with 381 MiB
available against roughly 400 MiB needed, and would not run the full stack. It
is `t3.small` for that reason. If this alert becomes persistent rather than
occasional, the answer is the next instance size, not further tuning.

## Reaching the monitoring

Each service is bound to `127.0.0.1` and no port is open for any of them.
They are published through Nginx on port 80:

| | URL | Credentials |
| --- | --- | --- |
| Prometheus | http://13.63.25.252/prometheus/ | basic auth, `viewer` |
| Alertmanager | http://13.63.25.252/alertmanager/ | basic auth, `viewer` |
| Grafana | http://13.63.25.252/grafana/ | its own login, `admin` |

Credentials are on the instance and nowhere else:

```bash
sudo grep -E '^(MONITORING_|GRAFANA_)' /opt/claims-tracker/.env
```

**`/prometheus/-/` is refused at the proxy**, including `/-/reload` and
`/-/quit`, regardless of credentials. Reload from the instance instead:

```bash
curl -X POST http://127.0.0.1:9090/prometheus/-/reload
curl -X POST http://127.0.0.1:9093/alertmanager/-/reload
```

### When Nginx is the problem

If the proxy is what is broken, the tunnel still works:

```bash
ssh -i ~/.ssh/claims-tracker \
    -L 9090:127.0.0.1:9090 \
    -L 3000:127.0.0.1:3000 \
    -L 9093:127.0.0.1:9093 \
    ubuntu@13.63.25.252
```

**Keep the URL prefix on the tunnelled addresses.** Nginx does not add it —
the services are configured to serve under it, so it applies on the loopback
port too: `http://localhost:9090/prometheus/`,
`http://localhost:9093/alertmanager/`, `http://localhost:3000/grafana/`.

### Checking the configuration in use, not the file on disk

The configuration files are bind-mounted from `/opt/claims-tracker/monitoring`.
Mounting them as a directory is deliberate: single-file bind mounts pin an
inode, and the deploy replaces files rather than editing them, so the
container would keep reading the original indefinitely. That bug was live for
some time and nothing detected it — the file was correct, the deploy was
green, and the reload returned 200 while re-reading a stale copy.

So when a rule change looks as though it has not taken effect, **ask the
service what it is using** rather than reading the file:

```bash
curl -s -u viewer:PASSWORD http://13.63.25.252/prometheus/api/v1/status/config
curl -s -u viewer:PASSWORD http://13.63.25.252/prometheus/api/v1/rules
```

And confirm the mount is a directory:

```bash
docker inspect claims-tracker-prometheus-1 \
  --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{"\n"}}{{end}}'
```

## Useful commands

```bash
# what version is actually running
sudo grep ^APP_IMAGE= /opt/claims-tracker/.env

# what images are available to roll back to
sudo docker images claims-tracker --format '{{.Tag}}  {{.CreatedSince}}'

# follow the application live
cd /opt/claims-tracker && sudo docker compose logs -f app

# the deploy log from the last SSM deployment
aws ssm list-command-invocations --details --max-items 1 \
  --profile crestaneb --region eu-north-1 \
  --query 'CommandInvocations[0].CommandPlugins[0].Output' --output text

# force a redeploy of the current commit
gh workflow run deploy.yml
```

**Everything here needs `sudo`.** `/opt/claims-tracker/.env` is mode 600 and
owned by root, so `docker compose` run as `ubuntu` cannot read it. It does not
say so clearly — it reports that variables are unset, or starts containers
with empty configuration. This has already caught someone out once. If a
compose command behaves strangely, check for the missing `sudo` first.

## Known weaknesses

Stated here because an incident is the wrong time to discover them.

1. **There is no backup of the claims data.** The database is a Docker volume
   on the instance's root disk. If the volume is lost, the claims are gone.
   Snapshots of the EBS volume, or managed PostgreSQL, is the fix and has not
   been done.
2. **There is no redundancy.** One instance, one database, one availability
   zone. Any instance-level failure is a full outage, and recovery means
   repairing that instance rather than failing over.
3. **Recovery has never been tested from a destroyed instance.** The fire
   drill tested alerting, not rebuilding. The AMI is pinned so that Terraform
   cannot replace the instance by accident, but that is prevention rather
   than a tested recovery path.
4. **The site is plain HTTP.** Passwords and session cookies travel
   unencrypted.

## Incident log

| Date | What happened | Severity | How long | What was learned |
| --- | --- | --- | --- | --- |
| 2026-12-04 | Deliberate fire drill: application container stopped to test alerting | — | ~6 min | Both `ApplicationDown` and `DatabaseUnreachable` fired at exactly their configured `for` intervals and resolved after the restart, confirming the path from metric to delivered email. Two things only surfaced because the drill was run: `docker compose` fails confusingly when run without `sudo`, because `.env` is root-only; and a first reading of the alert state was wrong because the output was parsed badly — Prometheus's own `ALERTS` series was what settled it. Check the system's own record, not a summary of it. |
