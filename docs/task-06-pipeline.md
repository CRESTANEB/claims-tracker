# Task 6 — CI/CD pipeline

[`../.github/workflows/deploy.yml`](../.github/workflows/deploy.yml) runs on
every push to `main`, and tests only on pull requests.

```
push to main
  │
  ├─ test ──────── Postgres service container, 41 pytest tests
  │                   (pull requests stop here)
  │
  └─ deploy ────── assume AWS role through OIDC
                   docker build
                   docker save | gzip
                   upload artifact to S3
                   SSM Run Command on the instance
                     └─ deploy.sh: pull artifact, load, compose up,
                        health check, roll back on failure
                   check /health answers from the internet
```

## Why it is shaped this way

**No AWS credentials are stored in GitHub.** The repository has four
variables and **zero secrets**. The workflow asks GitHub for a short-lived
OIDC token and trades it for temporary AWS credentials. The alternative — an
IAM user access key in a repository secret — is a long-lived credential that
has to be rotated and can be exfiltrated by anything that can read the
workflow environment.

The trust policy allows exactly one repository and one branch:

```
repo:CRESTANEB@313298177/claims-tracker@1483123336:ref:refs/heads/main
```

Without that `sub` condition, **any** GitHub repository in the world could
assume the role. The `aud` condition is checked as well, so a token minted for
a different audience is refused.

Note the numeric ids. This repository issues an **immutable subject claim**:

```bash
gh api repos/CRESTANEB/claims-tracker/actions/oidc/customization/sub
# {"use_default":true,"use_immutable_subject":true,
#  "sub_claim_prefix":"repo:CRESTANEB@313298177/claims-tracker@1483123336"}
```

Matching the ids rather than the names is the stronger option: the trust
survives a rename of either the organisation or the repository, and it cannot
be taken over by someone registering a name that was given up. The ids come
from `gh api orgs/<org> --jq .id` and `gh api repos/<owner>/<name> --jq .id`,
and are set as the `github_org_id` and `github_repo_id` variables.

**Port 22 is never opened to GitHub.** The runner does not connect to the
instance at all. It calls `ssm:SendCommand`, and the SSM agent already running
on the instance picks the work up over its own outbound connection. Deploying
over SSH would mean either opening port 22 to GitHub's entire runner IP range,
or storing a private key in a repository secret. Neither is necessary.

The permission is scoped to one instance and one document:

```hcl
resources = [
  "arn:aws:ec2:eu-north-1:640667140151:instance/i-...",
  "arn:aws:ssm:eu-north-1::document/AWS-RunShellScript",
]
```

**S3 carries the artifact.** The pipeline builds the image once, saves it to a
compressed tar and uploads it. The instance pulls that exact image rather than
rebuilding from source, so what was tested is what runs. Building on a
`t3.micro` would also be slow and memory-tight.

The instance reads the artifact using its **instance role**, through the
metadata service. There is no AWS access key on the box, and the role is
read-only on the `artifacts/` prefix — it cannot write to the bucket or read
the backups.

**Concurrency is limited** to one deploy per branch, so two quick pushes
cannot race each other onto the instance.

## The deploy script

[`../deploy/deploy.sh`](../deploy/deploy.sh) runs on the instance as root.

1. On the very first deploy, generates the database password with
   `openssl rand -hex 24` and writes `.env` with mode 600. The password is
   created on the instance and never leaves it: not in git, not in Terraform
   state, not in GitHub.
2. Downloads the image tarball and the production compose file from S3.
3. `docker load`, then points `APP_IMAGE` at the new tag.
4. `docker compose up -d`.
5. Polls `/health` for up to 90 seconds.
6. **If the new version is not healthy, rolls back** to the previous image and
   exits non-zero, which fails the pipeline.

The previous image is kept so a rollback has something to go back to; anything
older than 24 hours is pruned.

## Secrets, and the constraint behind this choice

The database password would normally live in SSM Parameter Store or Secrets
Manager. Both are denied by the account's service control policies. Generating
it on the instance and keeping it in a root-only file is the next best option
available here: it is never transmitted, never stored anywhere a third party
can read, and is regenerated if the instance is rebuilt.

If this were production, the password would be in Secrets Manager with
automatic rotation, and the instance role would grant
`secretsmanager:GetSecretValue` on that one secret.

## Repository configuration

Four variables, no secrets:

| Variable | Value |
| --- | --- |
| `AWS_ROLE_ARN` | `arn:aws:iam::640667140151:role/claims-tracker-github-actions` |
| `ARTIFACT_BUCKET` | `claims-tracker-f7d56490` |
| `INSTANCE_ID` | `i-0ec2d42fe3c350a74` |
| `PUBLIC_IP` | `13.63.25.252` |

```bash
gh variable list --repo CRESTANEB/claims-tracker
gh secret list   --repo CRESTANEB/claims-tracker   # empty
```

## Verification

### The live pipeline

Run [47311482358](https://github.com/CRESTANEB/claims-tracker/actions/runs/47311482358):
`test` 35s, `deploy` 59s, both green. It built commit `6d74e20`, published a
47.7 MiB artifact to S3 and deployed it. On the instance:

```
APP_IMAGE=claims-tracker:6d74e209d8725178da9984570b81c75935465b58
app  claims-tracker:6d74e209d8725178da9984570b81c75935465b58  Up (healthy)
db   postgres:16-alpine                                        Up (healthy)
```

The running container is the exact image the pipeline built, by commit SHA.

Through Nginx from the internet afterwards:

| Check | Result |
| --- | --- |
| `/` | 200, landing page |
| `/app/` | 200, nine claims rendered, 7 prefixed links |
| `/app/claims/new` | 200 |
| `/health` | 200 `{"status":"ok"}` |
| `/metrics` | 404, still not proxied |
| `POST /app/claims/3/status` to `paid` | **400**, status rules enforced behind the proxy |
| `POST /app/claims/3/status` to `approved` | **302** |
| port 8000 from the internet | closed |
| port 5432 from the internet | closed |

### The manual pre-flight

The whole deploy path was also exercised before any push, using local
credentials in place of the OIDC step. SSM reported `Success`:

```
[deploy] first deploy: generating database credentials
[deploy] downloading artifact
[deploy] loading image
[deploy] starting containers
[deploy] waiting for health
[deploy] healthy
[deploy] deployed claims-tracker:preflight-20261204124120
```

Afterwards, through Nginx from the internet:

| Path | Before deploy | After deploy |
| --- | --- | --- |
| `/` | 200 | 200 |
| `/app/` | 502 | **200**, claims list rendered |
| `/health` | 502 | **200** `{"status":"ok"}` |
| `/metrics` | 404 | 404 (still not proxied, as intended) |

## What went wrong on the way

1. **`set: Illegal option -o pipefail`.** `AWS-RunShellScript` runs its
   commands under `/bin/sh`, which on Ubuntu is dash, and `pipefail` is a
   bash feature. The commands sent through SSM now use `set -eu`. `deploy.sh`
   itself keeps `set -euo pipefail` because it has a bash shebang and is
   executed directly.
2. **`aws: not found`.** Cloud-init installed Nginx and Docker but not the AWS
   CLI, so the instance could not fetch its own artifact. Rather than
   installing it by hand over SSH, the cloud-init template was corrected and
   the instance replaced with `terraform apply -replace=aws_instance.app`, so
   the running box still matches the code that defines it. The Elastic IP
   survived the replacement, so the address did not change.
3. **`Not authorized to perform sts:AssumeRoleWithWebIdentity`** on the first
   live pipeline run. The trust policy expected
   `repo:CRESTANEB/claims-tracker:ref:refs/heads/main`, which is the form most
   documentation shows, but GitHub actually sent the immutable form with the
   numeric ids. The error message gives no hint of this: it says only "not
   authorized". CloudTrail did, because the failed `AssumeRoleWithWebIdentity`
   event records the subject that was presented:

   ```bash
   aws cloudtrail lookup-events \
     --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity \
     --region eu-north-1 --query 'Events[].CloudTrailEvent' --output text
   ```

   ```
   "userName":"repo:CRESTANEB@313298177/claims-tracker@1483123336:ref:refs/heads/main"
   "errorMessage":"Not authorized to perform sts:AssumeRoleWithWebIdentity"
   ```

   This is the one failure that could not have been caught before pushing: it
   needs GitHub to actually mint a token. Everything else was found by running
   the deploy manually first.

4. **The SSM agent did not register the first time.** It had started at boot
   before any instance profile existed, failed to get credentials, and backed
   off for 26 minutes. Restarting it fixed that instance. On the rebuilt
   instance the profile is attached from the start and registration took
   about 10 seconds with no intervention.
