# Incident response runbook

> **This file is a skeleton, not a draft.** The assessment requires the
> incident response procedures to be written by me, in my own words. Every
> section below is a heading and a set of questions to answer. Nothing here is
> generated prose, and the questions get deleted as each section is written.

---

## Before anything else

Answer these once, at the top of the file, and delete this block:

- Who is on call, and how are they reached?
- What counts as an incident here, as opposed to a problem to look at on
  Monday?
- Where does the team talk during an incident?
- Who decides to roll back?

---

## Severity levels

Define them. A workable shape is three levels, but pick what you can defend.

For each level state:

- [ ] what it means in terms of **user impact**, not internal symptoms
- [ ] an example from this system
- [ ] how fast someone must start work on it
- [ ] who gets told, and when
- [ ] whether it justifies waking someone

| Severity | User impact | Example here | Response time | Who is told |
| --- | --- | --- | --- | --- |
| | | | | |

---

## General procedure

The order to work in, whatever the alert. Write it as numbered steps someone
can follow at 3am without thinking.

A good version covers, in roughly this order:

- [ ] **Detection** — how you found out, and confirming it is real rather than
      a monitoring fault
- [ ] **Severity** — classifying it using the table above
- [ ] **Communication** — who is told first, where, and what the first message
      says
- [ ] **First response** — stopping the bleeding before diagnosing. What is
      the safe immediate action?
- [ ] **Diagnosis** — the specific commands to run on this system
- [ ] **Recovery** — getting back to normal, and confirming it
- [ ] **Escalation** — when to stop trying and get help, and from whom
- [ ] **Closing** — how you decide it is over, and telling people
- [ ] **Postmortem** — when one is required and who writes it

---

## Per-alert procedures

One section per alert. The alert annotations in
[`../monitoring/prometheus/alerts.yml`](../monitoring/prometheus/alerts.yml)
link here by anchor, so the headings must keep these exact names.

For each one answer:

- What does this actually mean has happened?
- What are users seeing right now?
- What is the first thing to check, and the exact command?
- What is the most likely cause, from experience with this system?
- What is the fix?
- How do you confirm it is fixed?
- When do you escalate instead?

### ApplicationDown

### HostDown

### DatabaseUnreachable

### HighErrorRate

### HighLatency

### DiskFillingUp

### DiskAlmostFull

### MemoryPressure

---

## Useful commands for this system

Fill these in as you write the sections above, so the runbook is specific to
this deployment rather than generic advice. Starting points you already know
work:

```bash
# reach the monitoring (nothing is exposed to the internet)
ssh -i ~/.ssh/claims-tracker -L 9090:127.0.0.1:9090 -L 3000:127.0.0.1:3000 \
    -L 9093:127.0.0.1:9093 ubuntu@<elastic-ip>

# what is running
sudo docker ps
sudo docker compose -f /opt/claims-tracker/docker-compose.yml ps

# logs
sudo docker compose -f /opt/claims-tracker/docker-compose.yml logs --tail 100 app

# is it healthy from outside
curl -s http://<elastic-ip>/health

# restart just the application
cd /opt/claims-tracker && sudo docker compose restart app

# what version is deployed
sudo grep ^APP_IMAGE= /opt/claims-tracker/.env

# roll back to the previous image by hand
# (the deploy does this automatically when a new version fails its health check)
sudo docker images claims-tracker --format '{{.Tag}}'
```

**Note:** these need `sudo`. `/opt/claims-tracker/.env` is mode 600 and owned
by root, so `docker compose` run as the `ubuntu` user cannot read it and fails
without a clear error. Worth saying in the runbook, because it will catch
someone out.

---

## Incidents that have actually happened

Keep a short log. Even the deliberate ones are worth recording, because they
prove the procedure works.

| Date | What happened | Severity | How long | What was learned |
| --- | --- | --- | --- | --- |
| 2026-12-04 | Deliberate fire drill: application container stopped to test alerting | — | ~6 min | _(to fill in)_ |
