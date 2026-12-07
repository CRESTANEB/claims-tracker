# Approach and challenges

One section per task. Each covers what I built and what I left out on purpose,
one decision where I chose between two reasonable options, and the thing that
went wrong — with its cause, not just its fix.

A note on the shape of this. Nearly everything interesting here came from a
check that was meant to be routine: a drift check that proposed destroying a
database, a process count that counted itself, a test suite that deleted the
data it was testing against. The pattern is consistent enough that it is worth
stating once up front — **I stopped trusting exit codes and started checking
effects**, and that single habit is responsible for most of what follows.

---

## Task 1 — Version control

### Approach

I wrote the specification before any code: one `claims` table, four statuses,
the exact transitions allowed between them, six routes, and an explicit list of
what was out of scope. Everything after that was built to it.

`.gitignore` is the first commit, ahead of the application. Not early —
**first**. Once a secret is committed it lives in the history, and once pushed
it has to be treated as compromised and rotated no matter what you do to the
repository afterwards. Making it the first commit means there is never a
window in which that can happen.

Commit messages explain *why*, not what — the diff already shows what changed.

### Left out deliberately

No branch protection, no signed commits, no Conventional Commits, no
CHANGELOG. Each of those automates something that does not exist here: release
notes for a project with no releases, impersonation defence in a repository
with one contributor.

### The decision: working on `main`

I worked directly on `main` with no feature branches and no pull requests.
Normally I would not, and I would not on a team — changes should be reviewed
before they reach `main`.

The justification is that review is a gate, and with no second person I needed
a different gate rather than no gate. The pipeline is it: the `deploy` job has
`needs: test`, so 85 tests must pass before anything reaches the server, and a
deployment that fails its health check rolls itself back. Nothing arrives
unverified, even though nothing is reviewed.

Branch protection on `main` is the first thing I would add with a second
contributor. It is worth nothing now — I own the repository and could lift it
whenever it blocked me — and it becomes real the moment it constrains somebody
other than me.

### What went wrong: I ignored the wrong generated file

I initially put `infra/.terraform.lock.hcl` in `.gitignore`, alongside
`.terraform/` and `*.tfstate`. It looks like the same category of thing. It is
the opposite.

`.terraform/` is a local cache and `*.tfstate` can contain secrets, so both
are correctly excluded. The lock file pins provider versions so that everyone
— including CI — resolves exactly the same providers. Ignoring it means CI can
silently use a different AWS provider version from the one I tested against,
and the symptom is an unexplained difference in a plan.

The test I was applying was "is this file generated?" The right test is **"does
this file determine a reproducible result?"** Corrected in `d73cc35`; the lock
file is committed.

### What I would add next

A `gitleaks` pre-commit hook. I scan for secrets before pushing, and it has
caught a real leak — but it depends on me remembering, which is precisely what
automation is for.

---

## Task 2 — Containerization

### Approach

The application image is `python:3.12-slim` running Gunicorn as a non-root
user. Two services in Compose: the application and PostgreSQL.

Three details carry most of the security value:

- **`useradd` runs before `COPY`.** The user is created first, so the
  application code ends up owned by root. The process cannot rewrite its own
  source.
- **PostgreSQL has no `ports:` section at all.** It is reachable only over the
  private Compose network.
- **The application publishes to `127.0.0.1:8000`**, not `0.0.0.0`. Nginx on
  the host is the only thing that can reach it.

The healthcheck runs through Python's `urllib` rather than `curl`, because
`curl` is not in the slim image, and `urlopen` raises on a 503 so an unhealthy
application exits non-zero. `CMD` is exec-form so Gunicorn is PID 1 and
receives `SIGTERM` directly instead of being killed after a timeout.

### Left out deliberately

No multi-stage build. Multi-stage earns its complexity when there is a compile
step or a toolchain to discard. Every dependency here is pure Python or ships
a wheel, so a builder stage would add a stage and save nothing.

### The decision: non-root, and what it actually buys

Running as uid 10001 does not stop an attacker doing what the application can
do — they still get the environment variables, which include the database
password, and network access to the database.

What it stops is them doing **more** than the application can do: no modifying
the application code, no installing tooling, no binding privileged ports, and
no uid 0 inside the container, which is where most published container escapes
begin.

I wanted to be able to state the limit as well as the benefit. "Non-root
because best practice" is not a defensible answer.

### What went wrong: the lock that was not doing anything yet

`init_db()` creates the schema, counts the rows, and seeds if the table is
empty. With eight Gunicorn workers starting at once, count-then-seed is a
race — every worker can see an empty table and insert the seed. There is a
`pg_advisory_xact_lock` around it.

I was told the lock prevented duplicate seeding. I tested it. Removing the
lock produced **nine rows** — no difference. Removing it again under different
conditions produced nine rows again.

Two clean experiments, both apparently confirming the claim, and both
meaningless. The actual cause only appeared on the third: taking `CREATE TABLE
IF NOT EXISTS` out of the transaction produced **54 rows**. DDL takes an
`ACCESS EXCLUSIVE` lock, and that was serialising the workers by accident. The
advisory lock was correct code that was not yet load-bearing.

This is the opposite of reassuring, which is why it is worth recording. Moving
schema creation into a proper migration step is the right next change, and it
is exactly what removes the accidental protection. The lock is what stops that
becoming a data bug.

The general lesson: an experiment that confirms what you expected has told you
nothing until you know *which* part of the system produced the result.

### A smaller one, same shape

Counting Gunicorn processes inside the container reported seven. There is no
`ps` in the slim image, so the count came from grepping `/proc/*/cmdline` — and
the grep matched its own command line. The real answer was three: one master
and two workers. The measuring instrument was the bug.

---

## Task 3 — Cloud infrastructure

### Approach

A VPC with one public subnet, an internet gateway, a route table, and a single
`t3.small` instance with an Elastic IP. Nginx runs on the host and proxies to
the application container on loopback.

Two inbound rules exist and nothing else:

| Port | Source | Why |
| --- | --- | --- |
| 80 | `0.0.0.0/0` | public web traffic to Nginx |
| 22 | a single `/32` | break-glass access |

There is no rule for 8000 or 5432, so even if a container were accidentally
bound to `0.0.0.0` it would still be unreachable. Two independent things would
have to be wrong.

IMDSv2 is required and the metadata hop limit is 1. The hop limit is the part
worth explaining: at 2 or more, a container — or an SSRF bug in the
application — can reach the metadata service and retrieve the instance role's
credentials. At 1 the response cannot cross the Docker bridge. On a host
running seven containers that is not theoretical.

### Left out deliberately

No load balancer, no auto-scaling group, no second availability zone, no NAT
gateway, no bastion host. The brief asks for a deployment that can be
demonstrated, not one that survives an AZ failure. A NAT gateway alone would
cost more per month than the entire rest of this stack and buy nothing, given
the application is already unreachable except through Nginx.

### The decision: SSM instead of a bastion, but SSH stays

Deployment and administration go through SSM Session Manager and Run Command.
No port, no key distribution, no extra instance to patch, and every command is
recorded in CloudTrail.

I kept SSH on a single `/32` anyway, and that is the part I had to think about.
SSM depends on the agent running, the instance profile being attached, and the
agent reaching the SSM endpoints — and all three failed on the first instance.
If SSH had been closed, the only recovery would have been replacing the box.

The question is not "SSH or SSM". It is "what do I use when SSM is the thing
that is broken?" On a production system that answer should be a documented
break-glass procedure with an audit trail rather than a permanently open rule.
Here it is one address on a demonstration instance.

### What went wrong: everything was created, nothing worked

The first deployment could not reach the instance at all. Terraform reported
success, the instance was running, the agent was installed.

The SSM agent starts at boot. On first boot it started **before any instance
profile existed**, failed to register, and backed off. It was still waiting
twenty-six minutes later. Restarting it registered the instance in seconds. On
the rebuilt instance, with the profile attached from the start, it registered
in about ten.

Nothing was misconfigured by the time I looked at it, which is what made it
hard. Terraform's model is the end state, and it was correct. The failure was
in the order things became true, and a service that starts before its
credentials exist retries on its own backoff curve, not on mine.

### The one I am most glad I caught

I was told EC2 was unavailable across the entire account — seven regions
probed, explicit service control policy denials in all seven, and a
recommendation to move to Lightsail, a separate AWS account, or GCP.

The region this project actually uses had never been tested. I said retest
there and the dry run succeeded immediately.

Seven consistent denials look like overwhelming evidence. **A large, consistent
sample is worthless if it excludes the one case that matters.** Had I accepted
it, the entire cloud half of this assessment would have been rebuilt on the
wrong platform.

### What I would change

The database is a Docker volume on the instance's root disk, which means the
instance is not really disposable and there is no backup. That is the single
biggest weakness in this deployment and it is recorded in the runbook as such.

---

## Task 4 — Cloud storage

### Approach

One private S3 bucket holding database backups under `backups/` and build
artifacts under `artifacts/`. Block Public Access on all four settings, ACLs
disabled entirely via `BucketOwnerEnforced`, SSE-S3 encryption with bucket
keys, versioning on, two lifecycle rules, and a bucket policy that refuses
plain HTTP.

Sharing is by presigned URL with an expiry. Nothing in the bucket is readable
without credentials, ever.

The bucket name ends in a random suffix rather than the account number. Bucket
names are globally unique and show up in error messages and DNS; using the
account ID would publish it for no benefit.

### Two details that are easy to get wrong

**ACLs are switched off, not configured.** `BucketOwnerEnforced` removes the
mechanism rather than setting it correctly — one fewer thing that can be made
wrong later.

**The TLS-only policy has an explicit `depends_on` the Block Public Access
resource.** Terraform infers order from references, and a bucket policy does
not reference BPA. Without the dependency it is free to apply the policy
first, leaving a window in which a mistake in that policy is genuinely public.
Ordering that Terraform cannot work out has to be stated.

### The decision: SSE-S3 rather than SSE-KMS

SSE-S3 is simpler and has no per-request key charge, and for build artifacts
and synthetic data that is the right trade.

Real patient data would want a customer-managed KMS key: key use is logged in
CloudTrail, and access can be revoked by changing the key policy rather than
by chasing down every bucket policy and IAM role. I wrote that reasoning into
the notes because the choice is only defensible once you say what would change
it.

### What went wrong: the fix that broke the next thing

Git Bash rewrites paths that look like Unix paths, so `-w /srv/app` reached
Docker as `C:/Program Files/Git/srv/app`. The standard fix is
`MSYS_NO_PATHCONV=1`.

That fixed Docker and broke the AWS CLI. The CLI here is a Windows binary, and
with path conversion disabled it could no longer resolve `/c/Users/...` local
paths. The result was **ten test failures that looked like S3 permission
problems** and were nothing of the kind.

An environment variable applies to everything in that shell, including the
tools that needed the behaviour you just turned off. The real fix was
per-command: `MSYS_NO_PATHCONV` for Docker, Windows-style paths for the CLI.

I lost time to this because the failures looked like an IAM problem, and I went
looking at policies before I questioned the shell.

### What I would add next

The backup is a manual `pg_dump` piped to `aws s3 cp`. It should be a scheduled
job with a restore test, because a backup nobody has restored is a hypothesis.

---

## Task 5 — Infrastructure as code

### Approach

Everything in AWS is Terraform — 40 resources, no console clicks. Provider
versions pinned, the lock file committed, `default_tags` on the provider so
every resource is tagged without repeating it.

The guard rails are in the code rather than in my discipline:

- `allowed_account_ids` makes an apply against the wrong account fail rather
  than succeed quietly
- `ssh_allowed_cidr` has a validation rule that **rejects `0.0.0.0/0`**, so the
  insecure value cannot be set by accident
- `instance_type` validates against the free-tier list
- the alert email is regex-validated

Drift is checked with `terraform plan -detailed-exitcode`, which exits 0 for no
changes and 2 for changes — so it works in a script, not just by eye.

### The decision: local state, and saying so

State is local and git-ignored. This account's service control policies block
the usual remote backends, so the options were a local file or nothing.

I decided to keep it local and write it up as the weakness it is rather than
present it as a choice. No locking, no history, one laptop: a second person
could not safely run an apply, and losing the file means importing 40 resources
by hand. On any shared system this is the first thing I would change.

### What went wrong: a routine check that proposed deleting the database

The instance took its AMI from a `most_recent = true` data source. Canonical
publishes new Ubuntu images regularly. One day the drift check returned:

```
# aws_instance.app must be replaced
  ~ ami = "ami-0001537deac7c909b" -> "ami-086cdc5fb4423be9f" # forces replacement
# aws_eip_association.app must be replaced
Plan: 2 to add, 4 to change, 2 to destroy.
```

The claims live in a Docker volume on that instance's root disk. **A command
whose entire purpose is to confirm that nothing has changed was proposing to
destroy every claim in the system** — and nobody had edited a line of
Terraform.

`most_recent = true` reads as "always run a current Ubuntu" and behaves as
something else, because `ami` forces replacement and the value moves on its
own. It is safe for choosing an image on a first apply and unsafe for tracking
one afterwards. The same applies to any data source whose value changes
without you.

I pinned the id in a variable and kept the data source for looking up what is
current. The same check now reports `0 to add, 2 to change, 0 to destroy`, and
moving to a newer image is an edit, a plan, and a decision.

Two things I took from it. Reading the plan is the job — `terraform plan` on a
stack nobody has touched looks like a waste of time, and it is the only reason
this was caught before an apply rather than after one. And pinning the AMI
avoids the accident without fixing the real problem, which is that a database
is sitting on a server that infrastructure code is entitled to replace.

---

## Task 6 — CI/CD

### Approach

Push to `main` runs tests, builds the image, publishes it to S3, deploys it
through SSM Run Command, and then verifies the result from outside.

GitHub holds **no AWS credentials and no SSH key.** It federates into a role
through OIDC, scoped to one repository and one branch. Port 22 is never opened
to GitHub, which is what lets the SSH rule stay a single `/32`.

The deploy script polls `/health` for 90 seconds and, if the new version does
not come up healthy, puts the previous image back and exits non-zero. Rollback
is the default behaviour of a failed deploy, not a manual step.

### The decision: SSM instead of SSH from CI

The common pattern is an SSH key in a CI secret. That means a long-lived
credential in GitHub and a security group rule for GitHub's address range,
which is large and changes.

SSM inverts it: the runner tells AWS what to run, and the agent on the
instance picks it up over an outbound connection. No inbound rule, no key, and
every command recorded in CloudTrail.

### What went wrong: the trust policy that could not match

The first pipeline run failed with `Not authorized to perform
sts:AssumeRoleWithWebIdentity`, and nothing else. No indication of which
condition failed.

CloudTrail had the answer. GitHub sends an **immutable** subject claim
containing numeric organisation and repository IDs:

```
repo:OWNER@<org-id>/NAME@<repo-id>:ref:refs/heads/main
```

Not the `repo:owner/name:ref:refs/heads/main` form in the documentation, which
simply never matches. Once I knew the shape it took five minutes.

The security benefit is real, which is why GitHub does it: matching IDs rather
than names means the trust survives a rename and cannot be hijacked by
somebody re-registering a repository name I gave up.

This is also the part of the system I would struggle most to defend, and I say
so in the reflection — those two numeric IDs are values I read out of
CloudTrail, not values I derived.

### A second one, smaller

The deploy failed with `set: Illegal option -o pipefail`. `AWS-RunShellScript`
runs commands under `dash`, not bash, and `pipefail` is a bash feature. A
bash-ism in a script that bash never runs.

### What I improved after the fact

The pipeline originally finished by checking that `/health` returned 200. That
proves *something* is serving — and a rolled-back application is perfectly
healthy, so a rollback and a successful deploy looked identical at the HTTP
layer.

It now asks the instance which image it is actually running and compares it to
the commit being deployed. A green pipeline means *this commit is live*, not
merely *the site is up*.

### What I would add next

A staging environment. Right now `main` deploys straight to the only instance
there is, and the rollback is the whole safety net.

---

## Task 7 — Site reliability engineering

### Approach

Two layers, deliberately independent.

**Inside the instance:** Prometheus scrapes the application and node-exporter,
eight alert rules in three groups, Alertmanager routing by severity, Grafana
for dashboards. **Outside the instance:** three CloudWatch alarms on the
hypervisor's own status checks, notifying an SNS topic.

The split is the point. Prometheus runs on the box it is watching, so it dies
with it. CloudWatch runs outside and still fires when the instance is
unreachable. Monitoring that shares a failure domain with the thing it
monitors is not monitoring.

Each service is bound to `127.0.0.1` and the security group has no rule for
any of their ports. They were originally reachable only over an SSH tunnel,
which is the right default and no use at all to someone assessing the system
who has no key. They are now published through Nginx on port 80, with the
protection each one lacks: Grafana has its own login, so it is served as it
is; Prometheus and Alertmanager have no authentication whatsoever and sit
behind basic auth.

Alertmanager is the one that matters most there, and it is the one most people
would open without thinking: silencing an alert is a *write*. An
unauthenticated Alertmanager on the internet lets a stranger switch the
monitoring off. Prometheus also runs with `--web.enable-lifecycle`, so it
serves `/-/quit`; the whole `/-/` tree is refused at the proxy regardless of
credentials, because basic auth over plain HTTP is one leaked password away
from someone shutting the monitoring down.

### The decision: `absent()` rather than `up == 0`

The obvious alert for a database failure is `up{job="claims-app"} == 0`. **It
would never fire.** The application answers `/metrics` perfectly well without a
database, so `up` stays 1 while nothing works.

The signal is the disappearance of a metric, not the disappearance of a target:

```promql
absent(claims_total) == 1
```

An alert that looks correct and can never fire is worse than no alert, because
it produces confidence instead of a gap you know about. I only found this by
asking what each alert would do in the specific failure it was named for,
rather than whether the expression was valid.

### What went wrong: the configuration never reached the process

This is the one I would lead with, because every layer above it reported
success and none of them was lying — they were each telling the truth about
something that did not matter.

Publishing the monitoring meant serving Prometheus and Alertmanager under URL
prefixes, which needs a configuration change. I made it, deployed, and the
change had no effect. The deploy was green. The file on the instance was
correct. The reload endpoint returned 200.

The container was reading a different file:

```
ON HOST        inode 327583   contains the change
IN CONTAINER   inode 310660   does not
```

A single-file bind mount binds an *inode*, and `aws s3 sync` writes a
replacement rather than editing in place. Every deploy had handed the host a
new inode while the container carried on reading the original. Prometheus
reloaded obediently and re-read the same stale file, and said so with a 200.

**This had been true since the monitoring was added.** Every deploy that
touched an alert rule had shipped it to the instance and not to the process.
The `--delete` on that sync had a comment saying it meant a deleted rule stops
being evaluated; it did not. Nothing in the system could have told me, because
nothing compares what is running to what is in the repository.

It only surfaced because the prefix change was visible in Prometheus's own
API, so I had a way to ask "what configuration are you actually using?"
rather than "did the file get there?" Mounting the directory instead of the
files fixed it.

Two things I took from this. **A reload that returns 200 only proves it
re-read a file**, not that it read the right one. And the reason I caught it
is the same reason I caught the others: I checked the effect, not the status.

### Also went wrong: the alerting path died silently

Serving Alertmanager under a prefix moved its API as well as its UI.
Prometheus was still posting alerts to `/api/v2/alerts` against a service now
answering on `/alertmanager/api/v2/alerts`.

Nothing reported an error. Prometheus listed the Alertmanager as `active`
throughout, because that field is configuration rather than a health check.
Every notification would have been dropped, and the first sign of it would
have been an incident that nobody was told about.

After fixing it I did not trust the configuration either. I stopped
node-exporter, waited out the two-minute threshold, and followed the alert all
the way through:

```
2026-12-07T10:09:29+00:00 severity=/critical status=204 bytes=132
```

That line is the receiver recording the delivery. Rule fired, Prometheus
posted it to the new path, Alertmanager routed it to the critical receiver,
the receiver got it, and it resolved when node-exporter came back.

### What went wrong: my first reading of the fire drill

I stopped the application container to test the whole path — metric, rule,
`for` interval, Alertmanager, notification, resolution.

Then I reported that `ApplicationDown` had never fired.

It had. I had parsed the alert JSON badly, splitting on a character that put
each alert's name and its state on separate lines, so the two never lined up.
Prometheus's own `ALERTS` series showed both `ApplicationDown` and
`DatabaseUnreachable` firing at exactly their configured intervals and
resolving after the restart.

The same failure mode as the process count in Task 2: the instrument was
wrong, not the system. Twice in one assessment is enough to make it a rule —
**when a measurement surprises me, I check the measurement before I believe
it.**

The drill also turned up something I would never have found by reading
configuration: `docker compose` fails confusingly when run without `sudo`,
because `.env` is root-owned and mode 600. It does not say so — it reports
unset variables. That is in the runbook now, because it will catch somebody out
at the worst possible moment.

### What I would add next

Log aggregation. Metrics tell me something is wrong; the logs are still a
`docker compose logs` on one box. And backups, which belong on this list more
than they belong on any other.

---

## Bonus — Linux virtualisation with KVM

### Outcome: partially complete, and documented as such

A hardware-accelerated KVM guest runs with the specified resources and boots
cleanly. SSH into it was never achieved. Two of the three criteria are met and
the third is written up with its evidence rather than claimed.

### Approach

The host is Windows with Docker Desktop on the WSL2 backend, and Hyper-V
already owns the virtualisation extensions. A bare-metal KVM install would
have meant dismantling the Docker setup the other seven tasks depend on.

So: nested virtualisation, KVM inside the WSL2 distribution. I checked that
was possible before installing anything — `/dev/kvm` present, `svm` exposed,
`kvm_amd` loaded, systemd as init. The guest runs as `domain type='kvm'`,
which is the line that proves it is accelerated rather than emulated.

### What did not work

`virbr0` reports `NO-CARRIER` with no interfaces enslaved to it, while the
guest's tap device exists unattached. libvirt created both and did not join
them. That explains the otherwise confusing symptom: DHCP worked once, early
in boot, and nothing worked afterwards.

I tried user-mode networking with a host port forward, which needs no bridge
and no netfilter rules. QEMU accepted it and the host listened, but the
replacement NIC landed at a different PCI address, so the guest renamed it and
the generated network configuration no longer matched.

### The challenge worth recording: a corrupt file every tool called healthy

The first cloud image was truncated — 240 MB of an expected 621 MB, after a
resumed download spliced a retry onto a bad partial file. The guest booted
into an initramfs loop.

What makes it worth writing down is what the tools said:

```
qemu-img info   ->  file format: qcow2, virtual size: 3.5 GiB, corrupt: false
qemu-img check  ->  "1 leaked clusters ... no harm to data"
```

Both passed a file missing two thirds of its contents, because the qcow2
header sits at the start and looks valid regardless of what follows. Only the
published SHA-256 caught it.

**Tools that validate structure do not validate completeness.** The rebuild
downloads with no resume and verifies the checksum before using the file.

I also spent two rounds assuming the virtual machine was broken while its
console was showing a clean boot to a login prompt. The fault was entirely on
the host network side. Reading the guest's own console, instead of inferring
from the host, is what settled it.

### Why I stopped

The failures had moved away from KVM itself into successive layers of WSL2,
and three graded write-ups were still unwritten. A bonus criterion is worth
less than the documentation for the seven tasks being assessed.

On a host that was not already running Hyper-V this would have been a plain
libvirt install with bridged networking. Nested KVM inside WSL2 proves the
concept and inherits a cut-down kernel: no usable bridge, no netfilter
modules, no root.
