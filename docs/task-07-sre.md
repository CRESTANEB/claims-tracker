# Task 7 — Monitoring and alerting

The incident response procedures are in [`runbook.md`](runbook.md). This file
covers how the monitoring is built and how it was verified.

## What runs where

On the instance, in the same Compose stack as the application:

| Service | Port | Purpose |
| --- | --- | --- |
| Prometheus | 9090 | scrapes metrics, evaluates the alert rules |
| Alertmanager | 9093 | groups, routes and sends the notifications |
| Grafana | 3000 | dashboard |
| node-exporter | 9100 | host CPU, memory, disk |
| alert-sink | – | records that a notification was delivered |

**Every one is bound to `127.0.0.1`.** Confirmed on the host:

```
127.0.0.1:9090   127.0.0.1:9093   127.0.0.1:3000   127.0.0.1:9100
```

and the security group has no rule for any of them, so no port of theirs is
reachable directly.

### Reaching them

They are published through Nginx on port 80, which is what makes it possible
to put something in front of them:

| | URL | Protected by |
| --- | --- | --- |
| Grafana | http://13.63.25.252/grafana/ | its own login |
| Prometheus | http://13.63.25.252/prometheus/ | basic auth in Nginx |
| Alertmanager | http://13.63.25.252/alertmanager/ | basic auth in Nginx |

The split is the point. Grafana authenticates. **Prometheus and Alertmanager
do not authenticate at all** — and for Alertmanager that matters more than it
first appears, because silencing an alert is a write. Publishing an
unauthenticated Alertmanager means a stranger can switch the monitoring off.
Basic auth is the control they are missing, not an extra one.

Prometheus also runs with `--web.enable-lifecycle`, so it serves `/-/quit`.
The whole `/-/` tree is refused at the proxy regardless of credentials,
because basic auth over plain HTTP is one leaked password away from somebody
shutting the monitoring down.

This is a deliberate relaxation so the system can be assessed by someone with
no SSH key. The original design kept all three unreachable, and the tunnel
still works if Nginx is what is broken:

```bash
ssh -i ~/.ssh/claims-tracker \
  -L 9090:127.0.0.1:9090 \
  -L 9093:127.0.0.1:9093 \
  -L 3000:127.0.0.1:3000 \
  ubuntu@13.63.25.252
```

Keep the URL prefix on the tunnelled addresses — the services serve under it
themselves via `--web.route-prefix`, so Nginx is not what adds it.

Credentials are generated on the instance at first deploy and exist nowhere
else:

```bash
sudo grep -E '^(MONITORING_|GRAFANA_)' /opt/claims-tracker/.env
```

## What is scraped

| Job | Target | Why |
| --- | --- | --- |
| `claims-app` | `app:8000/metrics` | request rate, latency, claims by status |
| `node` | `node-exporter:9100` | CPU, memory, disk |
| `prometheus` | itself | so a total scrape failure is still visible |
| `alertmanager` | `alertmanager:9093` | the thing that delivers alerts needs watching too |

The application is scraped over the private Compose network by service name,
which is why `/metrics` never has to be exposed through Nginx.

## What is alerted on, and why

Eight rules in three groups. The split matters: the groups are the difference
between "wake someone" and "look at it tomorrow".

### Availability — users cannot use the service

| Alert | Condition | For |
| --- | --- | --- |
| `ApplicationDown` | `up{job="claims-app"} == 0` | 2m |
| `HostDown` | `up{job="node"} == 0` | 2m |
| `DatabaseUnreachable` | `absent(claims_total) == 1` | 3m |

`DatabaseUnreachable` deserves explanation. The application answers `/metrics`
even when the database is down — deliberately, so monitoring keeps working
during a database outage. That means `up` stays 1 and would not catch it. What
does disappear is `claims_total`, because the app cannot read the counts, and
`absent()` is what detects a series going missing. Without this rule, a
database outage would show as a healthy application serving errors.

### Quality — the service works, badly

| Alert | Condition | For |
| --- | --- | --- |
| `HighErrorRate` | 5xx share of requests > 5% | 5m |
| `HighLatency` | p95 request latency > 1s | 10m |

p95 rather than an average, because an average hides the tail: a handful of
very slow requests barely move a mean but are exactly what users complain
about.

### Capacity — it will break soon if ignored

| Alert | Condition | For |
| --- | --- | --- |
| `DiskFillingUp` | < 15% free on `/` | 10m |
| `DiskAlmostFull` | < 5% free on `/` | 5m |
| `MemoryPressure` | < 10% memory available | 10m |

Two disk thresholds on purpose: 15% is a warning with time to act, 5% is
critical because Postgres stops accepting writes when the disk fills.

### Deliberately not alerted on

- **CPU on its own.** A busy box is not an incident. It matters only when it
  makes requests slow, which `HighLatency` already catches.
- **Claims sitting in `submitted`.** It looks like a useful business alert but
  there is no agreed target for how fast a claim should be reviewed, and an
  alert with no agreed threshold is noise. It is a dashboard panel instead.

## Alertmanager routing

- Grouped by `alertname` and `severity`, so one incident is one notification
  rather than eight.
- `critical` waits 10s and repeats hourly; everything else waits 30s and
  repeats every 4 hours.
- Two inhibition rules: `HostDown` suppresses everything else on that host,
  because they are the same incident; and a critical alert suppresses the
  warning version of itself.

### Notification delivery

Alertmanager posts to a local receiver whose access log is the record of
delivery. In production this would be email, Slack or PagerDuty. Email needs
SMTP credentials this account does not hold, so the receiver stands in for it
and makes the path demonstrable.

## The limitation worth stating plainly

**Prometheus, Grafana and Alertmanager run on the instance they watch.** If
the instance dies, they die with it, and the alert saying so is never sent.
The alerts that matter most are the ones that cannot fire.

That is why there are also **CloudWatch alarms**, defined in
[`../infra/monitoring.tf`](../infra/monitoring.tf) and evaluated by AWS,
outside the box:

| Alarm | Metric | Catches |
| --- | --- | --- |
| `claims-tracker-instance-status-failed` | `StatusCheckFailed_Instance` | the OS has stopped responding |
| `claims-tracker-system-status-failed` | `StatusCheckFailed_System` | the AWS hardware underneath has failed |
| `claims-tracker-cpu-high` | `CPUUtilization` > 85% for 15m | a box about to stop answering |

Both status alarms use `treat_missing_data = "breaching"`: an instance that
stops reporting at all is the exact case they exist for, so silence must count
as failure rather than as health.

They publish to the SNS topic `claims-tracker-alerts`. Set `alert_email` in
`terraform.tfvars` to subscribe an address; AWS emails a confirmation link
that has to be clicked before anything is delivered.

**What is still not covered:** a network partition between the instance and
the internet, where the instance is healthy from AWS's point of view but users
cannot reach it. Catching that needs a check from outside AWS, which this
account has no budget for. It is a known gap, not an oversight.

### Why Alertmanager does not publish to SNS directly

Alertmanager supports SNS, which would give the in-box alerts external
delivery too. It would need AWS credentials, and the instance metadata service
is configured with `http_put_response_hop_limit = 1`, which stops containers
reaching it — that is what protects the instance role from being read through
a server-side request forgery bug in the application. Raising the limit to 2
to let Alertmanager reach SNS would weaken that protection for every container
on the box. The CloudWatch path covers the case that matters without it.

## Verification

### The monitoring stack

17 checks: all seven containers up, all four scrape targets up, 8 rules
loaded, application and host metrics present, Alertmanager reachable and known
to Prometheus, Grafana healthy with its data source and dashboard provisioned,
anonymous access refused, and all four ports closed from the internet.

### The fire drill

The application container was stopped on purpose and the alert followed from
metric to delivered notification.

| Alert | went pending | started firing | configured `for` |
| --- | --- | --- | --- |
| `ApplicationDown` | 10:54:19 | **10:56:19** | 2m |
| `DatabaseUnreachable` | 10:54:19 | **10:57:19** | 3m |

Both fired exactly one `for` interval after the condition became true.

Notifications, from the receiver's log:

```
2026-12-04T10:56:14+00:00 severity=/critical status=204
2026-12-04T10:57:14+00:00 severity=/critical status=204
```

Both went to the `critical` route. After the container was restarted both
alerts resolved on their own, and Alertmanager returned to holding nothing.

`up{job="claims-app"}` recorded 11 consecutive zero samples across the
outage, so the detection was real rather than inferred.

### The off-instance path, end to end

The in-box drill proves Prometheus and Alertmanager work. It does not prove a
human is told when the instance itself is gone, which is what the CloudWatch
alarms exist for. That path was tested separately by forcing an alarm:

```bash
aws cloudwatch set-alarm-state \
  --alarm-name claims-tracker-instance-status-failed \
  --state-value ALARM --state-reason "End-to-end notification test"
```

CloudWatch's own action history recorded the result:

```
Successfully executed action arn:aws:sns:eu-north-1:...:claims-tracker-alerts
```

for both the `ALARM` transition and the `OK` one, and both emails arrived. The
subscription shows a real subscription ARN rather than `PendingConfirmation`,
which is the difference between a topic that exists and one that delivers.

Forcing the state with `set-alarm-state` tests the notification path, not the
metric threshold. The thresholds themselves are left to be proved by the
metric, not by hand.

### Monitoring survives a deploy

After a full pipeline deploy, all seven containers were still running:

```
alert-sink  alertmanager  app  db  grafana  node-exporter  prometheus
```

The deploy replaces the application image and leaves the monitoring services
alone, so a release does not blind the monitoring that would report a bad
release.
