# AI usage log

A factual record of where an AI assistant (Claude, via Claude Code) was used on
this assessment, kept per task. The assessment requires this declaration.

The approach-and-challenges write-ups, the Task 7 incident response procedures
and the AI reflection answers are written by me, not generated.

---

## Task 1 — Version control integration

**What I asked for**
A Flask + PostgreSQL claims app matching a spec I had already written myself:
one `claims` table, the status flow, the six routes, synthetic Kenyan seed
data, and `.gitignore` / `.env.example` / README. I specified the stack, the
schema, the routes and the status rules; the assistant wrote the code to that
spec.

**What it produced**
- `.gitignore`
- `app/schema.sql`, `app/seed.sql`
- `app/db.py`, `app/app.py`
- `app/templates/base.html`, `index.html`, `new.html`, `error.html`
- `app/requirements.txt`
- `.env.example`
- `README.md`

**What I changed or questioned**
- The whole specification was mine before any code existed: the single
  `claims` table and its columns, the four statuses and the exact moves
  allowed between them, the six routes, and what was out of scope. The
  assistant implemented that spec; it did not choose it.
- I set the rules it had to work inside: build the smallest thing that meets
  the brief, parameterised SQL everywhere, all configuration from environment
  variables, containers as a non-root user, and Postgres never published.
- I required `.gitignore` to be the first commit, before any code.

**What it got wrong, or corrected after testing**
- It put `infra/.terraform.lock.hcl` in `.gitignore` alongside `.terraform/`
  and `*.tfstate`. That is wrong, and wrong in a way that is easy to miss: the
  cache and the state are local artefacts, but the lock file pins provider
  versions so that CI resolves exactly what I tested against. Ignoring it
  means CI can silently use a different provider version, and the symptom is
  an unexplained difference in a plan. Corrected in `d73cc35`.
- Line endings were not considered until I raised them. Git on Windows checks
  files out with CRLF, which would have left a trailing carriage return on
  every line of the shell scripts and the cloud-init commands that run on
  Linux — a failure that appears only on the server. `.gitattributes` now
  pins LF for every file that is executed or parsed there.

---

## Task 2 — Containerization with Docker

**What I asked for**
A Dockerfile and a Compose file for the app from Task 1, under constraints I
set: the container must run as a non-root user, Postgres must never be
published to the host or the internet, and all configuration must come from
environment variables.

**What it produced**
- `Dockerfile`
- `docker-compose.yml`
- `.dockerignore`
- updated `.env.example` (Compose-shaped) and `README.md`

**What I changed or questioned**
- The non-root container user and keeping Postgres off the host were my
  constraints, not its suggestions.
- I questioned its claim that the advisory lock was what prevented duplicate
  seeding. It had asserted that without testing it. When it did test, removing
  the lock changed nothing twice over, and only a third experiment isolated
  it. The comment in `db.py` now says what was measured rather than what was
  assumed.

**What it got wrong, or corrected after testing**
- Three bugs in its own throwaway test scripts, not in the delivered files:
  a `curl` fallback that printed the failure code twice, a process count that
  used `ps` (absent from `python:3.12-slim`), and a later count that matched
  the checking process's own command line and reported 7 gunicorn processes
  instead of 3.
- More usefully: it claimed the `pg_advisory_xact_lock` in `db.py` was what
  stopped duplicate seeding across gunicorn workers. Removing the lock and
  starting 8 workers still produced exactly 9 rows, twice, so the claim was
  not demonstrated. Isolating it properly — pre-creating the table and taking
  the DDL out of the transaction — gave 9 rows with the lock and 54 without.
  So the lock does work, but in the committed code the `CREATE TABLE IF NOT
  EXISTS` / `CREATE INDEX IF NOT EXISTS` in the same transaction were already
  serialising the workers. The original comment overstated the lock's role and
  has been corrected.

---

## Task 3 — Cloud infrastructure

**What I asked for**
Terraform for a VPC, public subnet, internet gateway, route table, security
group, Ubuntu EC2 instance, Elastic IP and a cloud-init script that installs
Docker and Nginx, serves a custom landing page and proxies to the app. I set
the constraints: SSH restricted to my own address, no other inbound port, and
the application never exposed directly.

**What it produced**
- `infra/versions.tf`, `variables.tf`, `network.tf`, `security.tf`,
  `compute.tf`, `outputs.tf`, `terraform.tfvars.example`
- `infra/cloud-init/user-data.yaml.tftpl`
- `ProxyFix` added to `app/app.py` so URLs work behind the `/app/` prefix
- `.gitignore` corrected to stop ignoring `.terraform.lock.hcl`

**What I changed or questioned**
- **It told me EC2 was blocked across the whole account and that I had to
  switch to Lightsail, a new AWS account, or GCP.** That was wrong. It had
  probed seven regions and never tested `eu-north-1`, which is this project's
  home region. I knew the project had one and told it to retest there, where
  a dry run succeeded immediately. The entire cloud half of the assessment
  would have been rebuilt on the wrong platform if I had taken its conclusion
  at face value.
- I set the region, the profile and the account, and told it to confirm the
  account before every command that creates or changes anything. That rule is
  now in `CLAUDE.md`.
- I set which AWS account and profile this project was allowed to touch, and
  required that the account be confirmed before any command that creates or
  changes resources.
- SSH restricted to my own address as a `/32` was my requirement.

**What it got wrong, or corrected after testing**
- Its first `.gitignore` excluded `.terraform.lock.hcl`. That file pins
  provider versions and is supposed to be committed; ignoring it defeats
  reproducible builds. Corrected.
- Its local nginx test reported "config fails to parse". The failure came from
  the test's own substitution of the upstream address, not the real config.
- It asserted a redirect test was failing. The app was correct: Werkzeug
  returns a relative `Location` header, which the test was not reading.
- Its functional suite passed once and then failed six checks on a second run,
  because the tests mutate claim rows and never reset them. Fixed by
  truncating and re-seeding at the start of the run.

- **The big one.** It probed seven AWS regions, found `ec2:*` and `ssm:*`
  denied by an organization SCP in all of them, and told me EC2 was blocked
  account-wide and that I had to switch to Lightsail, a new AWS account or
  GCP. It had not tested `eu-north-1`, which is this project's home region and
  the one place the SCP permits regional services. I knew the project had a
  home region and told it to retest there, where a dry-run succeeded. It had
  generalised a negative from an incomplete sample and presented it as proven.
  `CLAUDE.md` now records the rule: a denial in one region says nothing about
  another.
- A smaller one in the same area: it designed a test around
  `--image-id resolve:ssm:...`, which fails at the SSM lookup before EC2
  authorisation is ever evaluated. The result looked like an EC2 answer but
  was not one. Repeating it with a literal AMI ID gave the real answer.
- `terraform apply` failed on one of thirteen resources because it wrote
  `"SSH from the operator's address only"` as a security group rule
  description, and AWS rejects apostrophes there. Twelve resources were
  created and the SSH rule was not, which left port 22 closed rather than
  open. Fixed by removing the apostrophe and re-applying.

**Status: deployed.** 13 resources in `eu-north-1`, verified by 25 checks over
SSH and the AWS API.

---

## Task 4 — Cloud storage

**What I asked for**
A private S3 bucket in the same Terraform stack, then a demonstration of
upload, access control and retrieval from the command line. I set the
constraints: Block Public Access on, encryption on, versioning on, and sharing
by presigned URL only, never a public ACL.

**What it produced**
- `infra/storage.tf` (bucket, public access block, ownership controls,
  versioning, encryption, lifecycle rules, TLS-only bucket policy)
- bucket outputs in `infra/outputs.tf`
- `docs/task-04-storage.md`

**What I changed or questioned**
- Private bucket, Block Public Access on, encryption on, versioning on, and
  sharing by presigned URL rather than any public ACL were all my decisions,
  set before the task started.
- It added lifecycle rules and a TLS-only bucket policy that I had not asked
  for. I kept them after it justified each one, but I made it flag the
  additions rather than fold them in silently.

**What it got wrong, or corrected after testing**
- Its first demonstration run reported 10 failures that were all one bug in
  its own script: it had exported `MSYS_NO_PATHCONV=1` for Docker, which also
  stopped Git Bash translating local paths for the AWS CLI, so every local
  file argument was passed as `/c/Users/...` and could not be found. The
  permission checks in the same run were genuine; the file operations were
  not. Using Windows-style paths for the CLI arguments fixed it.
- Two things it added beyond what I asked for, and justified when challenged:
  lifecycle rules (versioning otherwise keeps every overwrite forever, and
  incomplete multipart uploads are billed) and a bucket policy denying
  non-TLS requests.

---

## Task 5 — Infrastructure as code

**What I asked for**
No new infrastructure. Task 3 and Task 5 share one Terraform stack, so this
was about proving the stack is correct IaC rather than writing more of it:
show the dependency graph, show it is idempotent, and prove it detects and
repairs drift. I asked for the write-up of state handling to be honest about
the local-state weakness rather than glossing it.

**What it produced**
- `docs/task-05-iac.md`
- a drift test: delete a security group rule with the AWS CLI, then show
  `terraform plan` catching it and `apply` repairing it

**What I changed or questioned**
- Keeping Terraform state local and git-ignored was my decision, and I told
  it to write that up as the weakness it is rather than gloss over it.
- I asked for proof that the stack actually self-heals rather than just a
  description of it, which is where the drift test came from.

**What it got wrong, or corrected after testing**
- Its first attempt to print the dependency graph produced nothing, because
  the filter it wrote did not match `terraform graph` output. It then showed
  the `plan -destroy` list and described it as destroy order, which is wrong:
  that output is sorted alphabetically and says nothing about ordering. Both
  corrected after looking at the raw output.

**Status: verified.** 21 resources, 24 dependency edges, idempotent, and drift
repaired in 2 seconds with 8 of 8 checks passing.

---

## Task 6 — CI/CD pipeline

**What I asked for**
A pipeline that tests, builds, stores the build in S3 and deploys to the EC2
instance. I set the constraints: GitHub Actions authenticates with OIDC and no
long-lived access keys, and the deploy goes through SSM Run Command so port 22
is never opened to GitHub.

**What it produced**
- `infra/iam.tf` (GitHub OIDC provider, deploy role, instance role and profile)
- `.github/workflows/deploy.yml`
- `deploy/deploy.sh`, `deploy/docker-compose.prod.yml`
- `tests/conftest.py`, `tests/test_app.py`, `requirements-dev.txt`
- `.gitattributes`
- `docs/task-06-pipeline.md`

**What I changed or questioned**
- I told it to use my own address on the commits rather than the GitHub
  no-reply one it had chosen. It rewrote all 21 commits, which was safe only
  because nothing had been pushed yet.

**What it got wrong, or corrected after testing**
- It wrote `set -euo pipefail` into the commands sent through SSM.
  `AWS-RunShellScript` runs them under dash, which has no `pipefail`, and the
  first deploy failed with `Illegal option -o pipefail`.
- Its cloud-init never installed the AWS CLI, so the instance could not
  download its own build artifact: `aws: not found`. It had written a deploy
  script that assumed a tool it had not installed.
- One test expectation was wrong rather than the code: it asserted three
  submitted claims in the seed data when there are four.
- Its first test suite passed once and failed on the second run, the same
  isolation mistake it had made in the shell tests earlier. Fixed with a
  truncate-and-reseed fixture.
- **It put my real home IP address into `docs/task-05-iac.md`**, in a file the
  assessors read, while writing up the drift test. The pre-push secret scan
  caught it. The working tree was fixed and the history rewritten so the
  address does not appear in any commit.

- The first live pipeline run failed on the OIDC step. It had written the
  trust policy with the subject claim in the form the documentation shows,
  `repo:OWNER/NAME:ref:refs/heads/main`, but this repository issues an
  immutable subject claim containing numeric ids. AWS's error says only "Not
  authorized", with no indication of what was presented; the actual claim came
  from the failed CloudTrail event.

Both the shell-option bug and the missing CLI were caught by running the
deploy manually before wiring up GitHub, not by the pipeline. The OIDC subject
mismatch could only surface once GitHub actually minted a token.

**Status: deployed.** Pipeline run 47311482358 green; the instance runs the
image built from the commit it deployed.

---

## Task 7 — Site reliability engineering

**What I asked for**
Prometheus, Grafana and Alertmanager on the instance, originally reachable
only over an SSH tunnel. Alert rules on what is worth alerting on.

Later I changed that requirement: the monitoring has to be reachable without
a key, because nobody assessing this will have one. I set the condition that
publishing it must not mean publishing it unprotected, which is what produced
the split — Grafana on its own login, and basic auth in front of the two that
have no authentication at all.

**What it produced**
- `monitoring/prometheus/prometheus.yml`, `monitoring/prometheus/alerts.yml`
- `monitoring/alertmanager/alertmanager.yml`, `monitoring/alert-sink/nginx.conf`
- `monitoring/grafana/` provisioning and one dashboard
- monitoring services added to `deploy/docker-compose.prod.yml`
- `infra/monitoring.tf` (SNS topic, three CloudWatch alarms)
- `docs/task-07-sre.md`
- `docs/runbook.md` as an empty skeleton only

**What I changed or questioned**
- It was going to run all the monitoring on the box it watches and leave it
  there. I pushed back: if the instance dies the alerts die with it. It then
  checked and found SNS and CloudWatch are both permitted in eu-north-1, and
  added alarms that AWS evaluates outside the instance.
- I chose the address the CloudWatch alarms notify, and confirmed the SNS
  subscription myself.
- The runbook and the incident response procedures are mine. It was only
  allowed to produce the skeleton and a checklist of what a good version
  covers.

**What it got wrong, or corrected after testing**
- It sized the box wrong. The monitoring stack needs about 400 MiB and the
  t3.micro had 381 MiB available, so it would have been killed for memory. It
  measured this before deploying rather than after, and moved to t3.small.
- Three of its first monitoring checks reported failures that were not real:
  it read a root-only `.env` without sudo and concluded Grafana was not
  provisioned, when it was, and it miscounted the alert rules.
- Its first fire drill hung and reported nothing. Its second said
  `ApplicationDown` never fired. Both were wrong. The alert had fired
  correctly; the script split the alerts JSON on `{`, which puts the alert
  name and its state on different lines, so it never matched. Prometheus's own
  `ALERTS` history showed pending at 10:54:19 and firing at 10:56:19, exactly
  the configured two minutes.
- The same drill also failed silently because `docker compose` was run as the
  `ubuntu` user, which cannot read the root-only `.env`. That one turned out
  to be worth knowing operationally and is now noted in the runbook.

**Status: deployed.** 17 verification checks passing, and a fire drill that
took an alert from metric to delivered notification and back to resolved.

---

## Bonus task — Linux virtualisation with KVM

**What I asked for**
A KVM guest running Linux, reachable over SSH, with sensible resource
allocation. I asked it to check my machine before proposing anything, because
Docker Desktop was already using Hyper-V and I did not want that disturbed.

**What it produced**
- `docs/bonus-kvm.md`
- install and build scripts for the WSL2 distro

**What I changed or questioned**
- I would not give it my WSL password, and it was blocked from escalating to
  root itself, so every privileged step was one I ran and reviewed first. That
  turned out to be useful: I read each install script before running it.
- I called time on this task. It had told me twice that the next attempt would
  be the last and then kept going, and the failures had drifted away from KVM
  into successive WSL2 layers. The three graded write-ups were still unwritten
  and worth more than a bonus.

**What it got wrong, or corrected after testing**
- It tried to install `qemu-kvm`, which does not exist on Ubuntu 26.04. It had
  used the package name from older guides without checking the release.
- It corrupted its own download by resuming a failed transfer, producing an
  image that `qemu-img info` called valid and `qemu-img check` called
  undamaged, while two thirds of the file was missing. Only the published
  SHA256 caught it. It then spent two rounds blaming the guest before reading
  the guest's console, which showed it booting perfectly.

**Status: partially complete.** Hardware-accelerated guest with the specified
resources, booting cleanly. SSH not achieved: WSL2 does not attach the guest
tap device to the libvirt bridge, and that cannot be changed without root.

---

## Front-end rebuild (after Task 7)

**What I asked for**
I opened the deployed application and the interface was not good enough. It
worked, but it looked like a first attempt: one block of inline CSS, no static
assets, and no client-side behaviour at all. I said it needed JavaScript and a
proper look, and left the visual direction open.

**What it produced**
- `app/static/css/app.css`, `app/static/js/app.js`
- rewrites of all four templates
- a summary query and two template filters in `app/app.py`
- restyled Nginx landing and unavailable pages in the cloud-init template
- 14 additional tests

**What I changed or questioned**
- I asked for JavaScript, and I wanted it to be real JavaScript rather than a
  framework and a build step bolted onto a Python app. It kept the whole thing
  to one plain file with no dependencies, which is the right size for this.
- I pushed back on the idea that the interface was fine because it passed its
  tests. Passing tests and being presentable are different things, and this is
  the only part of the system an assessor actually looks at.
- I was clear that nothing in the redesign was allowed to break working
  without JavaScript. Filtering stayed a set of links and the status changes
  stayed form posts.

**What it got wrong, or corrected after testing**
- Its first instinct was to preserve the exact CSS class name that three tests
  were counting, so that the tests would keep passing. That is backwards: the
  tests were asserting on styling, which is why a restyle broke them. It
  changed them to count a `data-status` attribute instead, which is a hook that
  exists for that purpose.
- It had claimed the colour choices were accessible before checking them. When
  it ran the palette through a contrast and colour-blindness check, the amber
  used for *submitted* failed the contrast gate on a light background. Rather
  than silently swapping the colour, it said so and kept it, because the chips
  and the chart segments always carry the status name in text beside the
  colour. I accepted that, but I wanted the failure stated rather than hidden.
- Two shortened figures came out inconsistent in the same column, `49.4K`
  beside `64.21K`. It only noticed by reading the rendered page.
- It could not take a screenshot: the sandbox refused to run a headless
  browser. So the layout has been verified by reading the served HTML and by
  me opening it, not by the assistant looking at it. I checked the rendering
  myself.

**Status: done.** 55 tests passing, three consecutive runs.

---

## Authentication and roles

**What I asked for**
I opened the application and a claim I had submitted did not appear in the
list. I also said the system needed authentication with at least two roles to
be presentable, and sent a screenshot of the broken list.

**What it produced**
- `app/auth.py`, `app/templates/login.html`
- role guards, CSRF checks and an audit trail in `app/app.py`
- a `users` table and `created_by` / `updated_by` columns
- `tests/test_auth.py`, and a rewritten `tests/conftest.py`
- README sections on signing in and on the limitations

**What I changed or questioned**
- The screenshot was mine, and it is what found the bug. The assistant had
  checked the served HTML and concluded the page was fine, because the claim
  **was** in the HTML. It was hidden underneath a sticky table header. It
  could not see that, and I could.
- Two roles and the shape of them were my call: a clerk records, a manager
  decides. I did not want a permissions system, I wanted two roles that work.
- I pushed on how assessors are supposed to get in once there is a login wall.
  That had not been thought through, and it is the kind of thing that makes a
  submission unassessable.

**What it got wrong, or corrected after testing**
- **It caused the original problem.** Its test suite truncated the claims
  table before every test and ran against the same database the local app
  serves, so every test run silently deleted any claim I had entered by hand.
  It had wired that up itself and had not noticed. The suite now creates and
  uses its own `_test` database, and appends the suffix in code so it cannot
  be pointed at live data by accident.
- It added the sticky header in the first place. Because the list is newest
  first, the row it covered was always the newest claim, so every new claim
  looked like a failed save and nothing automated could detect it.
- Its first ordering put the CSRF check ahead of the login check, so an
  anonymous POST got "that form has expired" instead of being sent to the
  sign-in page. Three tests caught it.
- It tried to write demonstration passwords straight into a committed file.
  That was blocked, correctly, and it reworked the deploy script to take them
  from repository secrets with a generated random fallback.

**Status: done.** 82 tests passing, and the sign-in flow checked end to end
over real HTTP as well as through the test client.
