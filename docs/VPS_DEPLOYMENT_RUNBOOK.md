# Attendance Manager — VPS Production Deployment Runbook

**Repository:** `WasimKaunain/AttendanceManager`  
**Production Branch:** `main`  
**Development Branch:** `feature/antigravity-development`  
**Document Version:** 1.0 (2026-12-12)

---

## 1. Introduction

This runbook is a chronological, command-by-command operational guide for deploying **Attendance Manager** onto a brand-new Ubuntu VPS.

### Architecture Deployed
```text
Internet (HTTPS :443 / HTTP :80)
   └─▶ Caddy 2.9 (172.19.0.5) [Let's Encrypt TLS + HSTS]
         └─▶ Frontend Nginx (172.19.0.4, internal only) [React SPA + /api/ rewrite + CSP]
               └─▶ FastAPI Backend (Uvicorn --workers 1, internal only)
                     └─▶ PostgreSQL 16 (named volume: attendancemanager_postgres_data_prod)
```

### Required External Services & Credentials
Before starting, have the following ready:
1. A domain name (for example `app.aintsol.com`) with DNS control.
2. **Cloudflare R2**: Endpoint URL, Access Key, Secret Key, and private Bucket name.
3. **Mailgun**: API Key, Mailgun sending domain, and From address (for admin password-reset OTPs).
4. **Google Maps API Key(s)**: Server key (`GOOGLE_MAPS_API_KEY`) and optional browser Maps JS key (`VITE_GOOGLE_MAPS_API_KEY`).
5. An existing `.dump` + `.sha256` backup if migrating data from an earlier server (**Mode B**), or none for a clean start (**Mode A**).

---

## 2. VPS Purchase and Specifications

| Resource | Mandatory Minimum | Recommended | Reasoning |
|---|---|---|---|
| **OS** | Ubuntu 22.04 LTS | **Ubuntu 24.04 LTS (64-bit)** | Tested against `deploy/bootstrap-vps.sh` and Docker apt repo |
| **CPU** | 1 vCPU | **2+ vCPUs** | Concurrent Docker image builds (Node/Vite + Python wheels) |
| **RAM** | 2 GB | **4 GB** | `bootstrap-vps.sh` warns below `1800 MB`; Vite + Python + Postgres |
| **Disk** | 15 GB SSD | **25+ GB SSD** | `bootstrap-vps.sh` enforces `10 GB` free; images + DB + backups |
| **Network** | Public IPv4, ports 22/80/443 | Static Public IPv4 | Required for DNS `A` record and Let's Encrypt ACME HTTP/TLS |

---

## 3. DNS Configuration

1. Create an `A` record pointing your production domain (e.g., `app.aintsol.com`) to the VPS public IPv4 address.
2. Wait for DNS propagation before running `deploy/deploy.sh`, otherwise Caddy cannot issue a Let's Encrypt certificate.
3. Verify from your local machine or the VPS:
   ```bash
   dig +short A app.aintsol.com
   getent hosts app.aintsol.com
   ```
   Both commands must return your VPS's public IPv4 address.

---

## 4. VPS Initial Configuration

### On Your Local Machine
Connect to the new VPS via SSH:
```bash
ssh root@<VPS_PUBLIC_IP>
```

### On the VPS
Update Ubuntu packages and create a non-root sudo administrator (if your provider only gave `root`):
```bash
apt-get update && apt-get upgrade -y
adduser deployadmin
usermod -aG sudo deployadmin
rsync --archive --chown=deployadmin:deployadmin ~/.ssh /home/deployadmin
```
Reconnect as `deployadmin` from your local machine:
```bash
ssh deployadmin@<VPS_PUBLIC_IP>
```
*(Note: Docker Engine, Docker Compose plugin, `git`, `openssh-client`, and UFW firewall rules allowing `OpenSSH`, `22/tcp`, `80/tcp`, and `443/tcp` are installed and enabled safely by `deploy/bootstrap-vps.sh` in Section 7.)*

---

## 5. GitHub Deploy-Key Configuration (On the VPS)

Use a dedicated **read-only** SSH deploy key rather than a personal GitHub password:

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
ssh-keygen -t ed25519 -C "attendancemanager-vps-deploy" -f ~/.ssh/attendancemanager_deploy -N ""
chmod 600 ~/.ssh/attendancemanager_deploy
chmod 644 ~/.ssh/attendancemanager_deploy.pub

# Trust GitHub's official SSH host key (never disable StrictHostKeyChecking)
ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts
chmod 644 ~/.ssh/known_hosts

# Display public key to add to GitHub
cat ~/.ssh/attendancemanager_deploy.pub
```

1. Open GitHub → `WasimKaunain/AttendanceManager` → **Settings → Deploy keys → Add deploy key**.
2. Paste the `.pub` output, name it (e.g., `prod-vps-readonly`), and leave **Allow write access** unchecked.
3. Verify SSH authentication on the VPS:
   ```bash
   ssh -i ~/.ssh/attendancemanager_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -T git@github.com
   ```
   Expected message: `Hi WasimKaunain/AttendanceManager! You've successfully authenticated, but GitHub does not provide shell access.`
   - **Troubleshooting**:
     - `Permission denied (publickey)`: Confirm `.pub` was added to `WasimKaunain/AttendanceManager` and `chmod 600 ~/.ssh/attendancemanager_deploy`.
     - `Host key verification failed`: Re-run `ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts`.

---

## 6. Clone the Repository (On the VPS)

Production **must** use `main` only (never `feature/antigravity-development`):

```bash
sudo mkdir -p /opt/attendancemanager
sudo chown -R "$USER:$USER" /opt/attendancemanager
GIT_SSH_COMMAND="ssh -i ~/.ssh/attendancemanager_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes" \
  git clone --branch main --single-branch git@github.com:WasimKaunain/AttendanceManager.git /opt/attendancemanager
cd /opt/attendancemanager
```

Verify the checkout:
```bash
git branch --show-current   # must output: main
git remote -v               # must output: git@github.com:WasimKaunain/AttendanceManager.git
git status --short          # must be empty
git rev-parse HEAD          # record initial commit SHA
```

---

## 7. Run Bootstrap (On the VPS)

```bash
sudo APP_DIR=/opt/attendancemanager ./deploy/bootstrap-vps.sh
```
- **Requires `sudo`**: Yes.
- **What it installs**: `ca-certificates`, `curl`, `gnupg`, `lsb-release`, `ufw`, `openssl`, `python3`, `git`, `openssh-client`, and official Docker Engine (`docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-buildx-plugin`, `docker-compose-plugin`).
- **What it validates**: Ubuntu OS, CPU/RAM/disk (`>=10 GB` free), outbound HTTPS, SSH port 22, Docker & Compose readiness, and existing `main` Git checkout via `deploy/pull-source.sh`.
- **What it configures**: Enables `docker` service at boot, enables UFW (`OpenSSH` + `22/tcp` allowed **before** `ufw --force enable`, plus `80/tcp` and `443/tcp`), creates `backups/` and `.deploy-state/` (`chmod 750`).
- **Idempotency**: Safe to re-run; skips Docker reinstall if already present and never overwrites `.env.docker.prod` or Docker volumes.

---

## 8. Production Environment Configuration

`deploy/configure.sh` writes `.env.docker.prod` (`chmod 600`) and `.deploy-state/install.mode`. Never commit `.env.docker.prod`.

| Variable | Purpose | Required? | Example / Placeholder | Where Obtained |
|---|---|---|---|---|
| `POSTGRES_DB` | PostgreSQL database name | Yes | `attendance_db` | Chosen in `configure.sh` |
| `POSTGRES_USER` | PostgreSQL role | Yes | `attendance_user` | Chosen in `configure.sh` |
| `POSTGRES_PASSWORD` | Database password | Yes | *(auto-generated)* | Generated by `configure.sh` |
| `DATABASE_URL` | URL-encoded SQLAlchemy URI (`@db:5432`) | Yes | `postgresql://attendance_user:<enc>@db:5432/attendance_db` | Generated by `configure.sh` |
| `SQL_ECHO` | SQLAlchemy query logging | No | `false` | Default `false` |
| `DB_SSLMODE` | Alembic SSL mode on internal bridge | Yes (Docker) | `disable` | Set by `configure.sh` / Compose |
| `ENVIRONMENT` | Disables Swagger/OpenAPI when `production` | Yes | `production` | `docker-compose.vps.yml` |
| `SECRET_KEY` | HS256 JWT signing key (`>=32` chars) | Yes | *(auto-generated)* | Generated (or preserved on migration!) |
| `PASSWORD_ENCRYPTION_KEY` | 32-byte Fernet key for `site_incharge` passwords | Yes | *(auto-generated)* | **Preserve existing key if restoring DB!** |
| `APP_DOMAIN` | Public domain for Caddy TLS | Yes | `app.aintsol.com` | DNS domain |
| `ACME_EMAIL` | Let's Encrypt certificate contact email | Yes | `admin@aintsol.com` | Admin email |
| `CORS_ORIGINS` | Allowed browser origins | Yes | `https://app.aintsol.com` | `configure.sh` |
| `PROD_VITE_API_BASE_URL` | Frontend build-time API prefix | Yes | `/api` | Default `/api` |
| `THRESHOLD` | Backend face similarity threshold | Yes | `0.75` | Default `0.75` |
| `TRUSTED_PROXY_CIDRS` | Internal Nginx IP trusted by `rate_limiter` | Yes | `172.19.0.4/32` | `docker-compose.vps.yml` |
| `FORWARDED_ALLOW_IPS` | Internal Nginx IP trusted by Uvicorn | Yes | `172.19.0.4` | `docker-compose.vps.yml` |
| `NGINX_TRUSTED_EDGE_PROXY_CIDRS` | Caddy IP trusted by Nginx | Yes | `172.19.0.5/32` | `docker-compose.vps.yml` |
| `CADDY_HTTP_PORT` / `CADDY_HTTPS_PORT` | Host ports bound by Caddy | Yes | `80` / `443` | Default `80` / `443` |
| `BACKUP_RETENTION_COUNT` | Verified backups retained on disk | No | `10` | Default `10` |
| `R2_ENDPOINT`, `R2_ACCESS_KEY`, `R2_SECRET_KEY`, `R2_BUCKET` | Cloudflare R2 object storage | Yes | `https://<id>.r2.cloudflarestorage.com` | Cloudflare R2 dashboard |
| `MAILGUN_API_KEY`, `MAILGUN_DOMAIN`, `MAILGUN_FROM` | Admin OTP email delivery | Yes | `mg.example.com` | Mailgun dashboard |
| `GOOGLE_MAPS_API_KEY`, `VITE_GOOGLE_MAPS_API_KEY` | Server geocode & browser map picker | Optional | *(API keys)* | Google Cloud Console |

> **CRITICAL MIGRATION NOTE**: If you are restoring an existing database (**Mode B**), you **must** set `PASSWORD_ENCRYPTION_KEY` (and ideally `SECRET_KEY`) in `.env.docker.prod` to the **exact** keys from the previous server; otherwise existing encrypted `site_incharge` passwords cannot be decrypted.

---

## 9. Configure and Deploy

```bash
cd /opt/attendancemanager
./deploy/configure.sh
sudo ./deploy/deploy.sh
```

### Phases Executed by `deploy/deploy.sh`
1. Validates clean `main` Git checkout (`validate_prod_git_checkout`).
2. Validates `.env.docker.prod` (without printing secrets) and Docker readiness.
3. Validates merged Compose config (`docker-compose.yml` + `docker-compose.prod.yml` + `docker-compose.vps.yml`).
4. Verifies DNS resolution for `APP_DOMAIN` and host ports `80`/`443`.
5. Builds `backend` and `frontend` Docker images.
6. Starts `db` and waits for `pg_isready` health.
7. If DB is empty (`0` public tables): runs **Mode A** (`alembic upgrade head`) or **Mode B** (`deploy/restore.sh` + `alembic upgrade head`). If DB already has tables: preserves data and runs `alembic upgrade head`.
8. Starts `backend`, `frontend`, and `caddy`, and waits for all 4 health checks.
9. Verifies `/api/` returns `{"status":"ok"}` and `/docs` returns `404`.
10. Atomically records release metadata in `.deploy-state/release-current.json` and runs an initial verified backup (`deploy/backup.sh`).

---

## 10. First Deployment Verification

```bash
./deploy/status.sh
./deploy/doctor.sh
curl -fsS https://app.aintsol.com/api/          # Expected: {"status":"ok"}
curl -s -o /dev/null -w "%{http_code}\n" https://app.aintsol.com/api/docs  # Expected: 404
```
Manual functional checks:
- Open `https://app.aintsol.com` in a browser (verify valid Let's Encrypt TLS padlock).
- Log in as admin, test `/projects/`, `/sites/` (map picker), worker creation, and `View Password`.
- Test forgot-password OTP delivery (Mailgun) and worker photo upload (Cloudflare R2).
- Verify Android `AttendCrew` release APK connectivity against `https://app.aintsol.com/api/`.

---

## 11. Database Migration vs. Fresh Installation

- **Fresh installation (Mode A)**: Starts with an empty `attendancemanager_postgres_data_prod` volume and runs `alembic upgrade head` (current head: `c3d4e5f6a7b8`).
- **Restore existing installation (Mode B)**: Copy your verified `.dump` and `.dump.sha256` to the VPS, select `restore` in `configure.sh` (or run `./deploy/restore.sh <path.dump>` against an empty DB). `restore.sh` verifies SHA-256, checks `pg_restore --list`, **refuses any non-empty database**, and requires typing `RESTORE`.
- **Incremental schema migrations**: Handled automatically during `deploy/update.sh` via `alembic upgrade head` after taking a backup.

---

## 12. Regular Production Operations

| Task | Command | Behavior |
|---|---|---|
| Status | `./deploy/status.sh` | Lists containers and Docker health states |
| Diagnostics | `./deploy/doctor.sh` | Validates env, Compose, DNS, network IPs, proxy env, Alembic rev |
| Logs | `./deploy/logs.sh [service]` | Tails logs (`caddy`, `frontend`, `backend`, `db`) |
| Restart | `./deploy/restart.sh [services]` | Restarts `backend`, `frontend`, `caddy` |
| Stop | `./deploy/stop.sh` | Stops containers cleanly; **preserves all volumes** |
| Start | `sudo ./deploy/deploy.sh` | Starts/reconciles stack safely |
| Backup | `./deploy/backup.sh` | Creates `.dump` + `.sha256` in `./backups/`, prunes old beyond retention |
| Restore | `./deploy/restore.sh <file.dump>` | Guarded restore into empty DB only |
| Update | `sudo ./deploy/update.sh` | Fast-forwards `origin/main`, backs up DB, builds, migrates, recreates |
| Rollback | `./deploy/rollback.sh` | Restores previous `backend`/`frontend` image IDs (no DB downgrade) |

---

## 13. Updating Production

1. Develop and test locally on `feature/antigravity-development`.
2. Push `feature/antigravity-development` and open a Pull Request into `main` on GitHub.
3. Review and merge the PR into `main`.
4. SSH into the VPS and run:
   ```bash
   cd /opt/attendancemanager
   sudo ./deploy/update.sh
   ```

---

## 14. Backup and Disaster Recovery

- **Location**: `/opt/attendancemanager/backups/attendance_db_prod_<YYYYMMDD_HHMMSS>.dump` (+ `.sha256`).
- **Off-VPS Copy (Mandatory for real DR)**: A backup stored only on the VPS is lost if the VPS disk fails. Periodically copy backups off-site from your local machine or external storage:
  ```bash
  rsync -avz deployadmin@<VPS_PUBLIC_IP>:/opt/attendancemanager/backups/ ~/attendance-manager-vps-backups/
  ```
- **Rollback vs. Restore**: `deploy/rollback.sh` restores only the previous `backend` and `frontend` Docker image IDs (`release-previous.json`) and refuses if `alembic current` differs from the previous release's `alembic_revision`. For schema-breaking rollbacks, use `deploy/restore.sh` into a fresh empty DB volume.

---

## 15. Troubleshooting

- **GitHub SSH error**: Check `ssh -i ~/.ssh/attendancemanager_deploy -T git@github.com` and `~/.ssh/known_hosts`.
- **Caddy TLS error**: Confirm DNS `dig +short A <domain>` matches VPS IP and ports `80`/`443` are open in `ufw status` and cloud provider firewall.
- **Backend unhealthy**: Run `./deploy/logs.sh backend` — check `SECRET_KEY`, `PASSWORD_ENCRYPTION_KEY`, `DATABASE_URL` URL-encoding, or `R2_ENDPOINT`.
- **Alembic error**: Confirm `DB_SSLMODE=disable` for internal Docker `db` and check `./deploy/logs.sh db`.
- **Disk full**: Run `df -h`, prune old unused Docker build cache (`docker builder prune`) — **never** run `docker volume prune`!

---

## 16. Production Maintenance Checklist

- **Daily**: Verify automated/cron backup succeeded and check `./deploy/status.sh`.
- **Weekly**: Copy latest `.dump` + `.sha256` off-VPS and run `sha256sum -c`.
- **Monthly**: Run `./deploy/doctor.sh`, check `df -h`, verify Caddy HTTPS renewal, and apply Ubuntu security updates (`sudo apt update && sudo apt upgrade -y`).
