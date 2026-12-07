# AI reflection

---

## 1. What I used AI for, across the tasks

I used Claude (through Claude Code) to produce the implementation. What it
produced was determined by a specification and a set of standing constraints I
wrote before any code existed, and by the corrections I made when its output
was wrong. The table separates the two.

The constraints that applied to every task, fixed up front: parameterised SQL
everywhere, all configuration from environment variables, containers run as a
non-root user, no secrets in git, and the smallest thing that meets the brief.

| Task | What I decided and directed | What the assistant produced |
| --- | --- | --- |
| **1** Version control | The whole application specification before any code: one `claims` table and its columns, the four statuses, the exact transitions allowed between them, the six routes, and what was out of scope. Required `.gitignore` to be the first commit, ahead of everything | Flask application, schema, synthetic seed data, `.gitignore`, `.gitattributes` |
| **2** Containerization | Containers run as a non-root user; Postgres never published to the host. Challenged its claim that an advisory lock was preventing duplicate seeding — it had asserted that without testing it, and testing showed something else was doing the work | Dockerfile, Compose files, healthchecks, resource limits |
| **3** Cloud infrastructure | The region, the account and the profile. **Rejected its conclusion that EC2 was unavailable** and directed it to retest where it had not looked. Free-tier instance types only. SSH restricted to a single address. Required the account be confirmed before any command that creates or changes resources | VPC, subnet, security group, EC2, Elastic IP, SSM registration |
| **4** Cloud storage | Private bucket, Block Public Access on, encryption on, versioning on, sharing by presigned URL and never a public ACL — all decided before the task started. Made it flag the lifecycle rules and TLS-only policy it added unasked rather than fold them in silently | S3 bucket, bucket policies, lifecycle rules, presigned URL workflow |
| **5** Infrastructure as code | Terraform state stays local and git-ignored, and is written up as the weakness it is rather than glossed over. Required proof that the stack self-heals rather than a description of it, which is where the drift test came from | All Terraform: 40 resources, variable validation, account guard |
| **6** CI/CD | OIDC federation rather than long-lived access keys. Port 22 never opened to GitHub, so deployment goes through SSM. Directed it to verify a criticism of the pipeline before acting on it, which is what found the real gap | Pipeline, OIDC trust policy, SSM deployment, automatic rollback |
| **7** SRE | Required a fire drill that took an alert from metric to delivered notification rather than a description of how alerting would work. Later decided the monitoring had to be reachable without an SSH tunnel, so that it can actually be assessed, and set the condition that publishing it must not mean publishing it unprotected | Prometheus, Alertmanager, Grafana, node-exporter, 8 alert rules, CloudWatch alarms |
| **Bonus** KVM | Ran every privileged step myself and read each script before running it. **Called time on the task** when the failures had moved away from KVM into successive WSL2 layers and three graded write-ups were still unwritten | Install and build scripts, the investigation, the write-up |
| Application hardening | Two roles and the boundary between them — a clerk records claims, a manager decides them; not a general permissions system. Generated passwords over fixed ones. Found the bug that hid newly created claims | Authentication, CSRF protection, account lockout, audit trail |

---

## 2. Which tools I used

**Claude Code, and Claude.** Nothing else.

No spec-driven development framework — no Superpowers, GSD, Spec Kit, OpenSpec
or BMAD, and no agent workflow framework.

I structured the work myself:

- **One task at a time, in order.** The next was not started until the
  previous one was verified working.
- **An interactive loop, not a hand-off.** I did not brief it once and come
  back to a finished result. It builds, and it stops to ask before going
  further whenever the next step is a decision I should be making — the
  region, the instance size, anything that costs money, anything that widens
  access. I watch what it produces as it goes, say what I want changed, and it
  revises before moving on rather than after. Most of the corrections in this
  document came out of that loop rather than out of a review at the end.
- **Build the smallest thing that meets the brief** — no extra features, tools
  or abstractions.
- **Every task ends with a verification pass** that produces evidence rather
  than a claim: 85 application tests, 17 container checks, 25 EC2 checks, 17
  S3 checks, 17 monitoring checks, and a fire drill with measured timings.
- **Root cause before fix.** When something broke, find out why before
  changing anything.
- **Documentation treated as part of the work, not a write-up at the end.**
  Every document here was drafted against facts checked in the repository and
  against the running system rather than from recollection, and I went through
  each one and changed what did not match how I had actually thought about it.
  The same loop as the code: produce, read, correct, repeat.

---

## 3. One example where an AI suggestion improved my work

**The pipeline could report success for a deployment that had rolled back.**

A background agent raised this against the CI/CD pipeline. My standing rule is
to find the root cause before changing code, so I directed it to verify the
claim rather than act on it.

**Most of the claim was wrong.** `deploy.sh` exits non-zero when a rollback
happens, SSM reports the command as `Failed`, and the build fails on that. The
status-polling loop is seeded with a non-success value, so exhausting its
attempts also fails the build. Both of the paths the criticism described were
already closed.

**One part of it held, and it mattered.** The pipeline finished by checking
that `/health` returned 200 through Nginx. That only proves *something* is
serving — and a rolled-back application is perfectly healthy. A rollback would
have been indistinguishable from a successful deployment at the HTTP layer.
The exit code happened to catch it, by coincidence rather than design.

So the pipeline now asks the instance which image it is actually running and
compares it to the commit being deployed:

```
instance reports: APP_IMAGE=claims-tracker:c495d116753620b1b494ee8077ea9f8c569845a2
expected:         APP_IMAGE=claims-tracker:c495d116753620b1b494ee8077ea9f8c569845a2
confirmed: the running image is this commit
```

A green pipeline now means *this commit is live*, not merely *the site is up*.

What I take from it: a criticism being mostly wrong is not a reason to dismiss
it. Acting on it unexamined would have meant "fixing" two things that were not
broken. Checking it properly found a third thing that was.

---

## 4. Where AI output was wrong, incomplete or subtly unsafe

### Terraform planned to destroy the database

The instance took its AMI from a `most_recent = true` data source. Canonical
published a new Ubuntu image, so a routine drift check returned:

```
# aws_instance.app must be replaced
  ~ ami = "ami-0001537deac7c909b" -> "ami-086cdc5fb4423be9f" # forces replacement
# aws_eip_association.app must be replaced
Plan: 2 to add, 4 to change, 2 to destroy.
```

The claims live in a Docker volume on that instance's root disk. Applying it
would have destroyed every claim in the system — as the result of a command
whose only purpose is to confirm that nothing has changed.

**How I caught it:** by running `terraform plan -detailed-exitcode` and
reading the output rather than trusting the exit code, before applying
anything. The AMI is now pinned in a variable, and the same check reports
`0 to add, 2 to change, 0 to destroy`.

The trap is general: `most_recent = true` is safe for choosing an image on a
first apply and unsafe for tracking one afterwards, because `ami` forces
replacement and the value moves on its own.

### It concluded EC2 was unavailable across the entire account

It probed seven regions, found explicit service control policy denials in all
of them, and concluded the account could not run EC2 at all — recommending
Lightsail, a separate AWS account, or moving to GCP.

It had never tested the region this project actually uses. I directed it to
retest there and the dry run succeeded immediately. The entire cloud half of
this assessment would have been rebuilt on the wrong platform.

**How I caught it:** a large, consistent, negative sample is still worthless if
it excludes the one case that matters. Seven denials looked like overwhelming
evidence and were evidence of nothing.

### It wrote my real home IP address into a document

The Task 5 notes included my actual residential IP address, in a file destined
for a repository that may be made public. It had come from the SSH restriction
and been pasted into prose as an illustration.

**How I caught it:** the secret scan I run before every push. It was replaced
with a documentation-range address and purged from the history. Worth noting
that this is not the kind of thing a secret scanner looks for — it is not a
credential, and nothing would have flagged it automatically.

### Monitoring configuration that never reached the process

Prometheus and Alertmanager had their configuration files bind-mounted
individually. A single-file bind mount binds an inode, and the deploy's
`aws s3 sync` writes a replacement file rather than editing in place — so
every deploy gave the host a new inode while the container carried on reading
the original.

Measured on the instance: the file on disk was inode 327583 and contained the
change; the container was reading inode 310660 and did not.

This had been true since the monitoring was added. Every deploy that touched
an alert rule shipped it to the instance and not to the process, and the
`--delete` on that sync did not mean what its comment claimed.

**How I caught it:** only because a change I made had a visible consequence in
Prometheus's own API, so I could ask what configuration it was *using* rather
than whether the file had arrived. Everything else said it had worked — the
sync copied the file, the deploy went green, and the reload endpoint returned
200 while re-reading the same stale file. A reload returning 200 proves it
re-read a file, not that it read the right one.

### An alert path that failed without saying so

Serving Alertmanager under a URL prefix moved its API as well as its user
interface. Prometheus kept posting alerts to `/api/v2/alerts` against a
service that now answered on `/alertmanager/api/v2/alerts`.

Prometheus listed the Alertmanager as `active` the whole time, because that
field reports configuration rather than a health check. Every notification
would have been dropped and the first sign would have been an incident nobody
was told about.

**How I caught it:** I did not trust the fix either. I stopped node-exporter,
waited out the alert's two-minute threshold, and followed it to the receiver's
own log — `severity=/critical status=204` — rather than reading the
configuration back and calling it proved.

### Its own test suite deleted my data

The test suite truncated the claims table before every test, against whatever
database was configured — which locally is the same database the development
application serves. Running the tests silently deleted any claim entered by
hand.

**How I caught it:** I entered a claim, it vanished, and I reported it as a
bug. The suite now creates and uses its own `_test` database, with the suffix
applied in code so it cannot reach live data even when run with a production
configuration in the shell.

### A generated password could be silently empty

`set -e` does not abort on a failed command substitution used as an argument.
So `DB_PASSWORD=$(openssl rand -hex 24)` on a host without `openssl` writes an
**empty** password and continues with exit code 0. This was already live in
the deploy script for the database and Grafana passwords.

**How I caught it:** testing the generation path on an image that has no
`openssl`, rather than only on the instance where it happens to be installed.
All secrets now go through a function that falls back to `/dev/urandom` and
fails loudly if it can produce nothing.

---

## 5. Two decisions I made without AI

### Requiring evidence instead of assertions

I decided early that no task was finished when the assistant said it worked.
Each one had to end with a verification pass that produced observable output —
not an exit code, and not a summary of what had been done.

I trusted my own judgment here because a tool reporting success is reporting
its own belief about what it did, and those are different things. The
assistant was repeatedly confident and wrong in ways that an exit code could
not express.

It paid for itself several times over. Checking effects rather than return
values is what caught `docker compose` failing silently when it could not read
a root-owned file, a deploy script that reported success while its shell had
rejected `set -o pipefail`, and an image download that every validation tool
called healthy while two thirds of it was missing. It is also where the
Terraform drift test came from, which is what found the plan that would have
destroyed the database.

### Reserving the written work for myself

I decided before starting that the approach write-ups, the incident response
procedures and this reflection would be written by me, and that the
assistant's role in them was limited to supplying verified facts and pointing
out technical mistakes in my drafts.

This cost time and was the right call. In an interview I will be asked to
defend this system, and the only parts I can defend are the parts I actually
reasoned through. Generated prose about my own decisions would read fluently
and collapse under the first follow-up question — and a write-up I cannot
stand behind is worth less than no write-up, because it invites exactly the
questions I could not answer.

It also changed the work itself. Having to explain each task in my own words
meant finding out what I did not yet understand while there was still time to
go and understand it.

---

## 6. One part I would struggle to defend

### The OIDC trust condition in `infra/iam.tf`

```hcl
github_oidc_subject = join("", [
  "repo:${local.github_owner}@${var.github_org_id}",
  "/${local.github_name}@${var.github_repo_id}",
  ":ref:refs/heads/${var.github_branch}",
])
```

I can explain what it does: it binds the deploy role to one repository and one
branch, using numeric IDs rather than names, so the trust survives a rename
and cannot be taken over by someone re-registering a name that was given up.

What I would struggle with is deriving that format from first principles. The
first pipeline run failed with `Not authorized to perform
sts:AssumeRoleWithWebIdentity`, and the cause was only found by reading
CloudTrail: GitHub sends an **immutable** subject claim containing numeric
organisation and repository IDs, not the familiar
`repo:owner/name:ref:refs/heads/main` form that the documentation shows. The
documented format simply never matches, and it fails in a way that gives no
indication why.

So the two numeric IDs in that expression are values I read out of CloudTrail
rather than values I derived. If the next OIDC failure looked different, I
would be back in CloudTrail rather than reasoning it out.

### The reverse proxy prefix handling, for the same reason

Nginx serves a landing page at `/` and proxies the application under `/app/`.
Three things have to agree for that to work, and they are in three different
places:

- `proxy_pass http://127.0.0.1:8000/;` — the trailing slash is what strips
  `/app` before forwarding
- `proxy_set_header X-Forwarded-Prefix /app;` — tells the application what was
  stripped
- `ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)` — makes
  the application trust exactly one proxy hop and put the prefix back when it
  builds URLs

Remove any one and the application still serves pages, but every link it
generates points at the wrong path. The failure is not an error — it is a
redirect loop or a 404 on a link that looks correct in the HTML.

I understand why each piece is there. What I am less sure of is the exact
boundary of what `ProxyFix` trusts, and why trusting exactly one hop is safe
here rather than a general setting. The answer is that nothing but Nginx can
reach the application port, so the header cannot be forged by a client — but
I had to reason that out rather than knowing it, and I would want to check it
again before reusing this pattern anywhere the application port was reachable
from somewhere else.
