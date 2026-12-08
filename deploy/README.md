# Deploying the API

Deploys are manual: **Actions → Backend deploy → Run workflow → staging or production**.
The workflow re-runs CI (lint, 72 tests on a throwaway Postgres, dependency audit, secret scan),
uploads the commit to a new release folder on the VPS and runs `deploy/remote_deploy.sh`, which:

1. installs the release into its own virtualenv
2. checks the config (refuses a missing or published `JWT_SECRET`)
3. takes a `pg_dump` (newest 14 kept in `backups/`)
4. applies pending migrations (`scripts/db_migrate.py`, all add-only)
5. switches the `current` symlink and restarts systemd
6. health check + smoke test (`/health`, public `/api/fleet` = 200, `/api/admin/overview` without a token = 401)
7. on failure, switches back to the previous release automatically

Only one deploy per environment runs at a time (workflow concurrency + `flock` on the server).

## One-time VPS setup (as root)

```bash
adduser --disabled-password --gecos "" deploy
apt install -y python3.12 python3.12-venv postgresql-client rsync
for env in production staging; do
  install -d -o deploy -g deploy /srv/everest-api/$env/{releases,shared,backups}
done
# secrets: one .env per environment, never in git
install -o deploy -g deploy -m 600 /dev/null /srv/everest-api/production/shared/.env   # then edit, see .env.example
install -o deploy -g deploy -m 600 /dev/null /srv/everest-api/staging/shared/.env      # PORT=5001, its own database
cp deploy/everest-api@.service /etc/systemd/system/ && systemctl daemon-reload
systemctl enable everest-api@production everest-api@staging
visudo -cf deploy/sudoers-deploy && install -m 440 deploy/sudoers-deploy /etc/sudoers.d/everest-deploy
# nginx: adapt deploy/nginx-api.conf, then nginx -t && systemctl reload nginx
```

Staging is a second database and port on the same VPS (`createdb everest_limo_staging`,
restored from a production dump with customer data scrubbed or from `db/baseline.sql`).

**First deploy on the existing server:** the current production app is not in this layout yet.
Copy today's `.env` into `/srv/everest-api/production/shared/.env`, stop the old process, then run
the workflow. Before that, run the migrations once by hand against a copy of production and compare
`pg_dump --schema-only` of production with `db/baseline.sql`.

Set these in the `.env` for production: `ENVIRONMENT=production`, `PUBLIC_SITE_URL`, `TRUSTED_PROXIES=127.0.0.1,::1`,
a fresh `JWT_SECRET`, and a dedicated database user (not `postgres`).

## GitHub settings (per environment: Settings → Environments → staging / production)

| Secret | Value |
|---|---|
| `DEPLOY_SSH_KEY` | private key whose public half is in `/home/deploy/.ssh/authorized_keys` (ed25519, deploy-only) |
| `DEPLOY_HOST` | VPS hostname or IP |
| `DEPLOY_KNOWN_HOSTS` | output of `ssh-keyscan <host>`, so the runner verifies the server |

Production approval: required reviewers on the `production` environment work on private repositories with a paid
plan (or on public repositories). Otherwise the manual "Run workflow" button is the gate.

## Rolling back

- Automatic: a failed health check restores the previous release.
- Manual: `ssh deploy@host /srv/everest-api/production/current/deploy/rollback.sh production`
- Database: migrations are add-only, so old code runs against the new schema. To undo one:
  `cd /srv/everest-api/production/current && .venv/bin/python -m scripts.db_migrate down --steps 1`,
  or `pg_restore --clean -d everest_limo backups/<file>.dump` for a full restore.

## Migrations

```bash
python -m scripts.db_migrate status
python -m scripts.db_migrate up --dry-run
python -m scripts.db_migrate up
```

| # | Change | Reversible |
|---|---|---|
| 001 | `notifications`, `notification_reads` (per-user read state) | yes, drops both tables |
| 002 | `payment_events` (each Stripe event applied once) | yes |
| 003 | `users.password_changed_at` (a reset signs out other sessions) | yes |
