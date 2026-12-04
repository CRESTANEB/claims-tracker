# Task 4 — Cloud storage

The bucket is defined in [`../infra/storage.tf`](../infra/storage.tf) and
created by the same `terraform apply` as the rest of the stack.

- **Bucket:** `claims-tracker-f7d56490`
- **Region:** `eu-north-1`
- **Purpose:** database backups (`backups/`) and, from Task 6, build artifacts
  (`artifacts/`)

The name ends in a random suffix because bucket names are global across all of
AWS. A random suffix rather than the account number, which would tell anyone
who saw the name which account owns the bucket.

## How it is configured, and why

| Setting | Value | Why |
| --- | --- | --- |
| Block Public Access | all four on | nothing here is ever public |
| Object ownership | `BucketOwnerEnforced` | switches ACLs off completely, so an object cannot be made public by ACL even by mistake |
| Encryption | SSE-S3 (AES256), bucket key on | encrypted at rest with no per-request key charge |
| Versioning | enabled | an overwritten backup or artifact can be recovered |
| Lifecycle | non-current versions expire after 30 days | versioning keeps every overwrite forever otherwise |
| Lifecycle | incomplete multipart uploads aborted after 7 days | failed uploads are billed while they sit there |
| Bucket policy | denies `aws:SecureTransport = false` | refuses plain HTTP, so credentials cannot go over the wire in the clear |

SSE-S3 rather than SSE-KMS is a deliberate choice for this data: build
artifacts and synthetic claims. Real patient data would want a
customer-managed KMS key, so key use is logged in CloudTrail and access can be
revoked by changing the key policy rather than the bucket policy.

## Commands

All of these use `--profile crestaneb --region eu-north-1`.

### Upload

```bash
aws s3 cp claims-backup.sql s3://claims-tracker-f7d56490/backups/claims-backup.sql
```

The backup itself comes from the running database:

```bash
docker exec claims-tracker-db-1 pg_dump -U claims_app --no-owner claims > claims-backup.sql
```

### Confirm what the server stored

```bash
aws s3api head-object --bucket claims-tracker-f7d56490 --key backups/claims-backup.sql
```

```
"ServerSideEncryption": "AES256"
"VersionId": "Gkzdkf14A9mAn7O6OdEK0O5pmQY8rudi"
```

### Retrieve

```bash
aws s3 cp s3://claims-tracker-f7d56490/backups/claims-backup.sql downloaded.sql
sha256sum claims-backup.sql downloaded.sql     # identical
```

### List

```bash
aws s3 ls s3://claims-tracker-f7d56490 --recursive --human-readable
```

### Share a file without giving anyone credentials

```bash
aws s3 presign s3://claims-tracker-f7d56490/backups/claims-backup.sql --expires-in 300
```

The URL carries a signature and an expiry. Anyone holding it can read that one
object until it expires, and nothing else. This is how files are shared from
this bucket. No object is ever made public.

### Recover a previous version

```bash
aws s3api list-object-versions \
  --bucket claims-tracker-f7d56490 --prefix backups/claims-backup.sql

aws s3api get-object \
  --bucket claims-tracker-f7d56490 --key backups/claims-backup.sql \
  --version-id Gkzdkf14A9mAn7O6OdEK0O5pmQY8rudi recovered.sql
```

## How the access control was verified

| Check | Command | Result |
| --- | --- | --- |
| Anonymous HTTPS GET | `curl https://<bucket>.s3.eu-north-1.amazonaws.com/backups/claims-backup.sql` | **403** |
| Anonymous listing | `aws s3 ls s3://<bucket> --no-sign-request` | **AccessDenied** |
| Plain HTTP | `aws s3api head-object --endpoint-url http://s3.eu-north-1.amazonaws.com ...` | **403**, denied by bucket policy |
| Presigned URL | `curl "<presigned>"` | **200**, checksum matches |
| Presigned URL from the EC2 box, which holds no AWS credentials | `ssh ... curl "<presigned>"` | **200**, checksum matches |
| Presigned URL with the signature altered | `curl "<url with signature replaced>"` | **403** |
| Round trip | `sha256sum` of original and downloaded | identical |
| Versioning | overwrite, then fetch the first `--version-id` | original recovered, latest unchanged |

17 checks, all passing.
