# Attendance Manager — VPS Production Deployment Guide

## 1. Recommended VPS Specifications
- **OS**: Ubuntu 22.04 LTS or Ubuntu 24.04 LTS (64-bit)
- **CPU**: 2 vCPUs minimum
- **RAM**: 2 GB minimum (4 GB recommended for Docker builds + PostgreSQL + FastAPI)
- **Disk**: 25 GB+ SSD (for Docker images, PostgreSQL volume, and timestamped backups)

## 2. Git Branching & Production Release Workflow
| Branch | Purpose |
|---|---|
| `feature/antigravity-development` | Active development and testing |
| `main` | Production branch (PR-reviewed & approved only) |

1. Develop and test locally on `feature/antigravity-development`.
2. Push `feature/antigravity-development` and open a Pull Request into `main`.
3. Review and merge the PR into `main` on GitHub.
4. On the VPS, `deploy/bootstrap-vps.sh` clones `main` automatically, `deploy/deploy.sh` refuses any branch other than `main` or any dirty working tree, and `deploy/update.sh` fast-forwards from `origin/main`.

## 3. Domain, DNS & Firewall Prerequisites
- Point an `A` (and optional `AAAA`) DNS record for your domain (e.g., `app.aintsol.com`) to the VPS public IPv4 address before running `deploy/deploy.sh`.
- `deploy/bootstrap-vps.sh` allows `OpenSSH` (`22/tcp`) **before** enabling UFW, and opens `80/tcp` and `443/tcp` for Caddy. PostgreSQL (`5432`) and FastAPI (`8000`) are never published to the host.

## 4. Dedicated Read-Only GitHub Deploy Key Setup
On the new VPS (do not use your personal GitHub password):
```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
ssh-keygen -t ed25519 -C "attendancemanager-vps-deploy" -f ~/.ssh/attendancemanager_deploy -N ""
chmod 600 ~/.ssh/attendancemanager_deploy
chmod 644 ~/.ssh/attendancemanager_deploy.pub

# Add GitHub's host key (never disable StrictHostKeyChecking)
ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts
chmod 644 ~/.ssh/known_hosts

# Display public key to copy into GitHub
cat ~/.ssh/attendancemanager_deploy.pub
```
1. On GitHub (`WasimKaunain/AttendanceManager`), open **Settings → Deploy keys → Add deploy key**.
2. Paste the `.pub` key, give it a title (e.g., `prod-vps-readonly`), and leave **Allow write access** unchecked.
3. Verify SSH authentication:
   ```bash
   ssh -i ~/.ssh/attendancemanager_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -T git@github.com
   ```
   - *Troubleshooting*: `Permission denied (publickey)` → verify `.pub` key was added to `WasimKaunain/AttendanceManager` and `chmod 600 ~/.ssh/attendancemanager_deploy`; `Host key verification failed` → re-run `ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts`.

## 5. First-Time VPS Setup & One-Command Deployment
1. Create an Ubuntu 22.04+ VPS and configure DNS (Section 3) and SSH access.
2. Configure the dedicated read-only GitHub deploy key on the VPS (Section 4).
3. Manually clone the repository's `main` branch onto the VPS:
   ```bash
   GIT_SSH_COMMAND="ssh -i ~/.ssh/attendancemanager_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes" \
     git clone -b main --single-branch git@github.com:WasimKaunain/AttendanceManager.git /opt/attendancemanager
   cd /opt/attendancemanager
   ```
4. Bootstrap Docker, firewall rules, and directories:
   ```bash
   sudo ./deploy/bootstrap-vps.sh
   ```
5. Generate the production environment file (`.env.docker.prod`, mode `600`):
   ```bash
   ./deploy/configure.sh
   ```
6. Run the production deployment:
   ```bash
   sudo ./deploy/deploy.sh
   ```
- `bootstrap-vps.sh` installs Docker, configures UFW safely (`OpenSSH` before `enable`), and validates the `main` checkout without overwriting it.
- `configure.sh` collects domain, ACME email, DB name/user, `fresh` vs `restore` mode, R2, Mailgun, and Google Maps keys, and generates random `POSTGRES_PASSWORD`, `SECRET_KEY`, and Fernet `PASSWORD_ENCRYPTION_KEY`.
- `deploy.sh` validates `main` + clean tree + `.env.docker.prod`, builds images, initializes/restores PostgreSQL, starts `backend`/`frontend`/`caddy`, verifies `/api/` + `/api/docs=404`, records atomic release metadata in `.deploy-state/`, and takes an initial backup.

## 6. Management Commands
| Command | Purpose |
|---|---|
| `sudo ./deploy/update.sh` | Verify `main` clean -> fast-forward `origin/main` -> backup -> build -> migrate -> recreate -> record release |
| `./deploy/pull-source.sh --update` | Fetch and fast-forward `origin/main` only (without deploying) |
| `./deploy/status.sh` | Show container status and health checks |
| `./deploy/doctor.sh` | Validate `.env.docker.prod`, Compose, DNS, network IPs, proxy trust, Alembic |
| `./deploy/logs.sh [service]` | Follow logs (`caddy`, `frontend`, `backend`, `db`) |
| `./deploy/backup.sh` | Create timestamped `.dump` + `.sha256` in `./backups/` with retention pruning |
| `./deploy/restore.sh <file.dump>` | Guarded restore into an empty DB (`RESTORE` confirmation required) |
| `./deploy/rollback.sh` | Restore previous `backend` & `frontend` image IDs (refuses schema mismatch) |
| `./deploy/restart.sh [services...]` | Controlled restart of `backend`, `frontend`, `caddy` |
| `./deploy/stop.sh` | Stop containers while preserving all persistent volumes |

## 7. Release Tracking & Rollback Behavior
- `.deploy-state/release-current.json` and `.deploy-state/release-previous.json` are written atomically (`tmp` + `fsync` + `os.replace`) only after a deployment succeeds, recording UTC timestamp, `commit_sha`, `branch`, `backend_image_id`, `frontend_image_id`, `alembic_revision`, and `result` (no secrets).
- `rollback.sh` restores the exact `backend_image_id` and `frontend_image_id` from `release-previous.json` and verifies `alembic current` matches `alembic_revision` (refusing automatic DB downgrades). Only one previous successful release generation is retained.
