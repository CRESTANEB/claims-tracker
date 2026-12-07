# AI reflection

> **Draft for review.** The facts here are verified against the repository,
> the git history and the live system. The wording is a starting point — it
> should end up in my own voice, because these are the answers most likely to
> be followed up in an interview.

---

## 1. What AI was used for, across the tasks

Claude (via Claude Code) wrote most of the implementation. The specification,
the constraints it worked inside, and several corrections were mine.

| Task | What the assistant produced | What I contributed |
| --- | --- | --- |
| **1** Version control | Flask application, schema, synthetic seed data, `.gitignore`, `.gitattributes` | Wrote the specification first: one `claims` table, four statuses, the allowed transitions, six routes, and what was out of scope. Required `.gitignore` to be the first commit |
| **2** Containerization | Dockerfile, Compose files, healthchecks, resource limits | Required non-root containers and that Postgres is never published to the host. Challenged its claim about the advisory lock, which was wrong when tested |
| **3** Cloud infrastructure | VPC, subnet, security group, EC2, Elastic IP, SSM | **Overruled its conclusion that EC2 was blocked across the whole account.** Set the region, the profile, and the rule that the account is confirmed before any command that changes resources |
| **4** Cloud storage | S3 bucket, policies, lifecycle rules, presigned URL workflow | Required a private bucket with Block Public Access, encryption, versioning, and presigned URLs rather than public ACLs — decided before the task started |
| **5** Infrastructure as code | All Terraform | Decided state stays local and git-ignored, and that it be written up as the weakness it is. Asked for proof the stack self-heals, not a description of it |
| **6** CI/CD | Pipeline, OIDC trust policy, SSM deployment, rollback | Required OIDC federation rather than long-lived access keys, and that port 22 is never opened to GitHub |
| **7** SRE | Prometheus, Alertmanager, Grafana, node-exporter, alert rules, CloudWatch alarms | Required that nothing in the monitoring stack is internet-facing and that it is reached over an SSH tunnel |
| **Bonus** KVM | Install and build scripts, the investigation | Ran every privileged step myself and read each script first. **Called time on the task** when the failures had drifted away from KVM into successive WSL2 layers |
| UI and authentication | Front end, two roles, CSRF, account lockout | Found the bug that hid newly created claims, with a screenshot — something no test could have caught. Specified the two roles and their boundary |

---

## 2. Tools, and how the work was actually structured

**Claude Code**, in the VS Code extension and the CLI.

**No spec-driven development framework** — no Superpowers, GSD, Spec Kit,
OpenSpec or BMAD.

The work was structured by hand instead, and the structure mattered more than
any tool would have:

- **One task at a time, in order.** The next was not started until the
  previous one was verified.
- **Build first, explain after.** No commentary until the thing worked.
- **Build the smallest thing that meets the brief.** No extra features, tools
  or abstractions.
- **Every task ends with a verification pass** that produces evidence rather
  than assertions — 85 application tests, 17 container checks, 25 EC2 checks,
  17 S3 checks, 17 monitoring checks, and a fire drill with measured timings.
- **A documentation split.** The approach write-ups, the incident response
  runbook and this reflection were reserved for me. The assistant supplied
  verified facts and reviewed drafts for technical mistakes rather than
  producing the prose.
- **Standing constraints fixed up front**, before any code: parameterised SQL
  everywhere, all configuration from environment variables, containers as a
  non-root user, no secrets in git, SSH restricted to one address.

That last point is the closest thing here to a spec-driven approach. The
constraints were written down before the first line of code and every task was
checked against them, which is most of what those frameworks are for.

---

## 3. One AI suggestion that improved the work

**What I prompted with:** *"i have opened the claims tracker and i think it
needs js.. for ui the ui doesnt look nice.. everything looks like for a
begineer"*

While the front end was being rebuilt, a background agent flagged that three
tests were counting the string `class="status status-approved"` as a proxy for
the number of rows in the table. Any restyle would fail those tests, and the
pipeline refuses to deploy when tests fail.

What made the suggestion valuable is that the obvious response to it was
wrong. The easy fix is to keep the class name so the tests keep passing. The
right fix is that **the tests should not have been asserting on styling at
all** — they now count a `data-status` attribute, a hook that exists for
testing and has no styling attached to it. Acting on the warning also turned
up a third coupled test that the warning itself had missed.

A close second: an agent pointed out that adding a login wall would lock the
assessors out of the deployed demonstration, before it was deployed. No test
would ever have caught that, because nothing about it is broken.

---

## 4. Where AI output was wrong, incomplete or unsafe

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

The underlying trap is general: `most_recent = true` is safe for choosing an
image on a first apply and unsafe for tracking one afterwards, because `ami`
forces replacement and the value moves on its own.

### It told me EC2 was blocked across the entire account

It had probed seven regions, found explicit denies from a service control
policy in all of them, and concluded the account could not run EC2 at all —
recommending Lightsail, a new AWS account, or moving to GCP.

It had never tested `eu-north-1`, which is this project's home region. I knew
the project had one, told it to retest there, and the dry run succeeded
immediately.

**How I caught it:** knowledge of the environment that the tool did not have.
Its sample was large and consistent and still unrepresentative. The entire
cloud half of this assessment would have been rebuilt on the wrong platform.

### Its own test suite deleted my data

The test suite truncated the claims table before every test, against whatever
database was configured — which locally is the same database the development
application serves. Running the tests silently deleted any claim entered by
hand.

**How I caught it:** I entered a claim, it vanished, and I reported it as a
bug. The suite now creates and uses its own `_test` database, with the suffix
applied in code so it cannot be pointed at live data even when run with a
production configuration in the shell.

### A generated password could be silently empty

`set -e` does not abort on a failed command substitution used as an argument.
So `DB_PASSWORD=$(openssl rand -hex 24)` on a host without `openssl` writes an
**empty** password and continues with exit code 0. This was already live in
the deploy script for the database and Grafana passwords.

**How I caught it:** testing the generation path on an image that has no
`openssl`, rather than only on the instance where it happens to be installed.
All secrets now go through a function that falls back to `/dev/urandom` and
exits non-zero if it can produce nothing.

---

## 5. Two decisions I made without AI

1. **Retesting EC2 in `eu-north-1` instead of accepting that it was blocked.**
   I trusted knowledge of how this account is actually organised over seven
   consistent negative results. A large consistent sample is still wrong if it
   excludes the one case that matters.

2. **Deciding which AWS account and profile this project was allowed to
   touch, and requiring that the account be confirmed before any command
   that creates or changes resources.** Getting that wrong is the kind of
   mistake that is easy to make once and expensive to unpick, so the rule
   is written into the project configuration rather than left to memory.

_Other real candidates, if either of the above does not suit: calling time on
the KVM bonus when three graded write-ups were still unwritten; the
application specification itself; the security constraints set before any code
existed; the two-role boundary; and choosing generated passwords over fixed
ones for the demonstration accounts._

---

## 6. The part I would struggle to defend

**The OIDC trust condition in [`infra/iam.tf`](../infra/iam.tf).**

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
documented format simply never matches, and fails in a way that gives no
indication why.

So the two numeric IDs in that expression are values I copied out of
CloudTrail rather than values I derived. If the next OIDC failure looked
different, I would be back in CloudTrail rather than reasoning it out — and
that is the honest limit of my understanding of it.

_Other candidates if I would rather point elsewhere: the
`absent(claims_total) == 1` alert expression and why an alert on `up` cannot
detect a database failure here, or the `ProxyFix` prefix handling that makes
the application work correctly under `/app/`._
