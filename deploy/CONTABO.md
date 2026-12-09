# Contabo VPS: automatic deploy, one-time setup

Both repos deploy to the Contabo VPS when `main` changes: tests first, deploy only if they pass.
**Nothing touches the live site until step 8.** Until then a push to `main` runs the checks and skips the deploy job.

| | Backend | Frontend |
|---|---|---|
| Live today | `/var/www/rideeverest/backend`, systemd `rideeverest-backend` | Nginx serves `/var/www/rideeverest/frontend/frontend/dist` |
| After setup | `/var/www/rideeverest/api/{releases,current,shared}`, same service name | releases in `/var/www/rideeverest/site/releases`, and the `dist` path becomes a symlink to the newest one |
| Nginx change | none | none |
| Rollback | automatic if `/health` fails, or `deploy/rollback.sh` | automatic if `/` is not 200 |

## 1. Deploy key (on your PC, PowerShell)
```
ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\everest_deploy -C github-deploy -N '""'
```
The `.pub` file goes to the VPS. The private file goes into a GitHub secret (step 6). Never paste it in chat.

## 2. Deploy user (on the VPS, as root)
```
id deploy || adduser --disabled-password --gecos "" deploy
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
echo 'restrict <paste the contents of everest_deploy.pub>' >> /home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys && chmod 600 /home/deploy/.ssh/authorized_keys
apt-get install -y rsync python3-venv postgresql-client
```

## 3. Restart permission, nothing else
```
echo 'deploy ALL=(root) NOPASSWD: /bin/systemctl restart rideeverest-backend' > /tmp/everest-sudoers
visudo -cf /tmp/everest-sudoers && install -m 440 /tmp/everest-sudoers /etc/sudoers.d/everest-deploy
```
The frontend switch is a symlink swap and needs no sudo. Only add `systemctl reload nginx` if you later change Nginx config.

## 4. Backend cutover (zero downtime, reversible)
The first "release" is a symlink to the code that is running now, so the service never moves.
```
systemctl cat rideeverest-backend          # note User, ExecStart flags, PORT, EnvironmentFile
install -d -o deploy -g deploy /var/www/rideeverest/api/releases /var/www/rideeverest/api/shared
ln -s /var/www/rideeverest/backend /var/www/rideeverest/api/releases/000-initial
ln -s releases/000-initial /var/www/rideeverest/api/current
cp /path/to/the/live/.env /var/www/rideeverest/api/shared/.env      # copy only, do not print it
chown deploy:deploy /var/www/rideeverest/api/shared/.env && chmod 600 /var/www/rideeverest/api/shared/.env
chown -R deploy:deploy /var/www/rideeverest/backend                  # the service will run as deploy
```
Point the unit at `current` with a drop-in (`systemctl edit rideeverest-backend`). Keep the port and flags your live unit uses, change only the paths and user:
```
[Service]
User=deploy
Group=deploy
WorkingDirectory=/var/www/rideeverest/api/current
EnvironmentFile=/var/www/rideeverest/api/shared/.env
ExecStart=
ExecStart=/var/www/rideeverest/api/current/.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port ${PORT} --workers 1 --no-server-header
```
Then, at a quiet hour: `systemctl daemon-reload && systemctl restart rideeverest-backend && curl -s localhost:$PORT/health`.
**Undo:** delete the drop-in, `daemon-reload`, restart. The old folder was never moved.
The old folder needs a `.venv` for this to work; if its venv has another name, use that path in `ExecStart`.

## 5. Frontend cutover (one command pair, a gap of milliseconds)
```
install -d -o deploy -g deploy /var/www/rideeverest/site/releases
mv /var/www/rideeverest/frontend/frontend/dist /var/www/rideeverest/site/releases/000-initial \
 && ln -s /var/www/rideeverest/site/releases/000-initial /var/www/rideeverest/frontend/frontend/dist
chown -h deploy:deploy /var/www/rideeverest/frontend/frontend/dist
chown -R deploy:deploy /var/www/rideeverest/frontend/frontend
curl -sI https://rideeverest.com | head -1        # must still be 200
```
**Undo:** `rm` the symlink, `mv` the folder back. The workflow refuses to deploy while that path is still a real folder.

## 6. GitHub secrets and variables
Settings > Environments > **production** in each repo.

| Where | Type | Name | Value |
|---|---|---|---|
| both | secret | `DEPLOY_SSH_KEY` | contents of the private key file |
| both | secret | `DEPLOY_HOST` | `94.72.113.199` |
| both | secret | `DEPLOY_KNOWN_HOSTS` | output of `ssh-keyscan -t ed25519 94.72.113.199` |
| backend | variable | `API_BASE` | `/var/www/rideeverest/api` |
| backend | variable | `API_SERVICE` | `rideeverest-backend` |
| backend | variable | `API_URL` | the public API base, no trailing slash |
| frontend | variable | `FRONTEND_WEB_ROOT` | `/var/www/rideeverest/site` |
| frontend | variable | `FRONTEND_LIVE_LINK` | `/var/www/rideeverest/frontend/frontend/dist` |
| frontend | variable | `SITE_URL` | `https://rideeverest.com` |
| frontend | variable | `VITE_GOOGLE_MAPS_API_KEY` | the browser Maps key (it is public in the bundle anyway; keep it referrer-restricted) |

Check the host key against the server before trusting the scan: on the VPS run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` and compare the fingerprint.

## 7. First deploy by hand (AUTO_DEPLOY still off)
Rotate the credentials first and put the new values in `/var/www/rideeverest/api/shared/.env`. Then:
Actions > **Backend deploy** > Run workflow > production. Watch it finish green, then the same for **Frontend deploy**.

## 8. Turn automatic deploys on
Settings > Secrets and variables > Actions > Variables > repository variable `AUTO_DEPLOY` = `true`, in both repos.
Test with a harmless commit to `main`: checks run, deploy runs, `/health` and `/` return 200.
Set it to anything else (or delete it) to stop automatic deploys; manual runs still work.
