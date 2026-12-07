#!/usr/bin/env bash
# Runs on the EC2 instance, started by SSM Run Command.
# Usage: deploy.sh <bucket> <tag>
#
# Pulls the image the pipeline built, swaps it in, and rolls back if the new
# version does not come up healthy.
set -euo pipefail

BUCKET="$1"
TAG="$2"
APP_DIR=/opt/claims-tracker
IMAGE="claims-tracker:${TAG}"

cd "$APP_DIR"

log() { echo "[deploy $(date -u +%H:%M:%S)] $*"; }

# Generate a secret of <bytes> random bytes, as hex.
#
# `set -e` does NOT abort on a failed command substitution used as an
# argument, so a plain "$(openssl rand -hex 24)" with openssl missing writes
# an EMPTY password and carries on. The failure then surfaces much later as a
# container that will not start, or worse, an account with a blank password.
# This checks the result and stops here instead.
gen_secret() {
  local bytes="$1" value=""

  if command -v openssl >/dev/null 2>&1; then
    value="$(openssl rand -hex "$bytes" 2>/dev/null || true)"
  fi

  # Every Linux has /dev/urandom, so this needs no package at all.
  if [ -z "$value" ] && [ -r /dev/urandom ]; then
    value="$(od -An -tx1 -N "$bytes" /dev/urandom 2>/dev/null | tr -d ' \n' || true)"
  fi

  if [ -z "$value" ]; then
    log "FATAL: could not generate a secret (no openssl, no readable /dev/urandom)"
    exit 1
  fi

  printf '%s' "$value"
}

# --- first run only: create the database password ------------------------
# Generated on the instance and never leaves it. Not in git, not in Terraform
# state, not in GitHub. Secrets Manager and SSM Parameter Store would be the
# usual homes for this; both are denied by the account's service control
# policies, so the next best thing is a file only root can read.
if [ ! -f .env ]; then
  log "first deploy: generating database credentials"
  umask 077
  cat > .env <<EOF
DB_NAME=claims
DB_USER=claims_app
DB_PASSWORD=$(gen_secret 24)
APP_IMAGE=${IMAGE}
EOF
  chmod 600 .env
fi

# Added later than the rest of .env, so an instance deployed before monitoring
# existed gets the password on its next deploy rather than failing to start.
if ! grep -q '^GRAFANA_PASSWORD=' .env; then
  log "generating Grafana admin password"
  printf 'GRAFANA_PASSWORD=%s\n' "$(gen_secret 24)" >> .env
  chmod 600 .env
fi

# The session signing key is a real secret: generated here, written only to a
# root-owned 0600 file, never passed through the pipeline, never printed and
# never committed.
if ! grep -q '^SECRET_KEY=' .env; then
  log "generating SECRET_KEY"
  printf 'SECRET_KEY=%s\n' "$(gen_secret 24)" >> .env
  chmod 600 .env
fi

# The two application account passwords.
#
# If DEMO_CLERK_PASSWORD / DEMO_MANAGER_PASSWORD arrive in the environment,
# they are used. The pipeline sets them from GitHub repository variables, so
# the values live in the repository settings and not in this file.
#
# With nothing supplied, a random password is generated and nobody can sign
# in until it is read off the instance:
#   sudo grep -E '^(CLERK|MANAGER)_PASSWORD=' /opt/claims-tracker/.env
# That is the safe default. A demonstration that reviewers must open needs
# known credentials instead, which is what the variables are for.
for ROLE in CLERK MANAGER; do
  if ! grep -q "^${ROLE}_PASSWORD=" .env; then
    SUPPLIED="$(eval "printf '%s' \"\${DEMO_${ROLE}_PASSWORD:-}\"")"
    if [ -n "$SUPPLIED" ]; then
      log "setting ${ROLE}_PASSWORD from the supplied value"
      printf '%s_PASSWORD=%s\n' "$ROLE" "$SUPPLIED" >> .env
    else
      # 16 hex characters, not 48. These get read off the instance and copied
      # by hand, so length has a real cost here. 64 bits of entropy behind a
      # five-attempt lockout is not the weak point in this system; the fact
      # that the site is plain HTTP is.
      log "generating ${ROLE}_PASSWORD"
      printf '%s_PASSWORD=%s\n' "$ROLE" "$(gen_secret 8)" >> .env
    fi
    chmod 600 .env
  fi
done

PREVIOUS_IMAGE="$(grep '^APP_IMAGE=' .env | cut -d= -f2- || true)"
log "current image: ${PREVIOUS_IMAGE:-none}"
log "new image:     ${IMAGE}"

# --- fetch the artifact ---------------------------------------------------
# Credentials come from the instance role through the metadata service. No
# access key is stored on this machine.
log "downloading artifact"
aws s3 cp "s3://${BUCKET}/artifacts/claims-tracker-${TAG}.tar.gz" /tmp/image.tar.gz --quiet
aws s3 cp "s3://${BUCKET}/artifacts/docker-compose.prod.yml" docker-compose.yml --quiet

# --delete so a rule or dashboard removed from the repository is removed here
# too, rather than lingering on the box.
log "syncing monitoring configuration"
aws s3 sync "s3://${BUCKET}/artifacts/monitoring/" ./monitoring/ --delete --quiet

# --- the Nginx site ------------------------------------------------------
# Deployed rather than baked in. cloud-init writes a copy on first boot so the
# instance serves something before any deploy has run; from then on this is
# the source of truth, so a routing change ships like any other change.
log "installing the Nginx site"
aws s3 cp "s3://${BUCKET}/artifacts/nginx/claims-tracker.conf" /tmp/claims-tracker.conf --quiet

# Prometheus and Alertmanager have no authentication of their own, so Nginx
# supplies it. Generated here, never in the repository or the pipeline.
if ! grep -q '^MONITORING_PASSWORD=' .env; then
  log "generating the monitoring password"
  printf 'MONITORING_USER=%s\n' "${MONITORING_USER:-viewer}" >> .env
  printf 'MONITORING_PASSWORD=%s\n' "$(gen_secret 8)" >> .env
  chmod 600 .env
fi
MON_USER="$(grep '^MONITORING_USER=' .env | cut -d= -f2-)"
MON_PASS="$(grep '^MONITORING_PASSWORD=' .env | cut -d= -f2-)"

# Grafana, Prometheus and Alertmanager each build absolute links from this.
# Persisted rather than taken from the environment, so that a later
# `docker compose up -d` run by hand produces the same URLs as a deploy.
if [ -n "${PUBLIC_BASE_URL:-}" ]; then
  if grep -q '^PUBLIC_BASE_URL=' .env; then
    sed -i "s|^PUBLIC_BASE_URL=.*|PUBLIC_BASE_URL=${PUBLIC_BASE_URL}|" .env
  else
    printf 'PUBLIC_BASE_URL=%s\n' "$PUBLIC_BASE_URL" >> .env
  fi
  chmod 600 .env
fi

# apr1 rather than bcrypt: openssl can produce it without extra packages, and
# nginx reads it natively. The file is root-only.
printf '%s:%s\n' "$MON_USER" "$(openssl passwd -apr1 "$MON_PASS")" \
  > /etc/nginx/.htpasswd-monitoring
chmod 640 /etc/nginx/.htpasswd-monitoring
chown root:www-data /etc/nginx/.htpasswd-monitoring

cp /tmp/claims-tracker.conf /etc/nginx/sites-available/claims-tracker

# Validate before reloading. A bad config that is never loaded is a failed
# deploy; a bad config that IS loaded takes the site down.
if nginx -t 2>/dev/null; then
  systemctl reload nginx
  log "Nginx reloaded"
else
  log "FATAL: the Nginx configuration is invalid, not reloading"
  nginx -t || true
  exit 1
fi

log "loading image"
gunzip -c /tmp/image.tar.gz | docker load
rm -f /tmp/image.tar.gz

# --- swap in the new version ---------------------------------------------
sed -i "s|^APP_IMAGE=.*|APP_IMAGE=${IMAGE}|" .env
log "starting containers"
docker compose up -d --remove-orphans

# --- make the monitoring config actually take effect ----------------------
# The Prometheus and Alertmanager configuration files are bind-mounted, so
# syncing them from S3 changes the file on disk and nothing else: the running
# process keeps the configuration it parsed at start-up. Before this, an
# edited alert rule reached the instance and was never loaded, and the deploy
# still reported success.
#
# Reloading rather than restarting avoids a gap in scraping. Both endpoints
# carry the route prefix the services are served under.
reload_config() {
  name="$1" port="$2" prefix="$3"
  for _ in $(seq 1 10); do
    if curl -fsS -X POST --max-time 5 "http://127.0.0.1:${port}${prefix}-/reload" >/dev/null 2>&1; then
      log "${name} configuration reloaded"
      return 0
    fi
    sleep 3
  done
  # Not fatal: the application is healthy and serving. Say so loudly, because
  # it means the alert rules on the box may not be the ones in this commit.
  log "WARNING: could not reload ${name}; its configuration may be stale"
  return 1
}

reload_config prometheus   9090 /prometheus/   || true
reload_config alertmanager 9093 /alertmanager/ || true

# --- prove it works, or go back ------------------------------------------
log "waiting for health"
healthy=0
for _ in $(seq 1 30); do
  # Errors are discarded: the first attempts fail while gunicorn is still
  # binding, and a connection-reset message in the deploy log reads like a
  # fault when it is just the wait working.
  if curl -fsS --max-time 5 http://127.0.0.1:8000/health 2>/dev/null | grep -q '"ok"'; then
    healthy=1
    break
  fi
  sleep 3
done

if [ "$healthy" != "1" ]; then
  log "NEW VERSION UNHEALTHY"
  docker compose logs --tail 40 app || true
  if [ -n "$PREVIOUS_IMAGE" ] && [ "$PREVIOUS_IMAGE" != "$IMAGE" ] \
     && docker image inspect "$PREVIOUS_IMAGE" >/dev/null 2>&1; then
    log "rolling back to ${PREVIOUS_IMAGE}"
    sed -i "s|^APP_IMAGE=.*|APP_IMAGE=${PREVIOUS_IMAGE}|" .env
    docker compose up -d
    log "rolled back"
  else
    log "no previous image to roll back to"
  fi
  exit 1
fi

log "healthy"

# Keep the previous image so a rollback is possible, drop anything older.
docker image prune -af --filter "until=24h" >/dev/null 2>&1 || true

log "deployed ${IMAGE}"
