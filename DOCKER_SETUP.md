# Attendance Manager — Docker Setup & Operations Guide

## 1. Architecture Overview

### Development Stack (`attendancemanager`)
- **Frontend (`attendancemanager-frontend-1`)**: Node 20 Vite HMR dev server on `0.0.0.0:5173` (`VITE_API_BASE_URL=http://localhost:8000`).
- **Backend (`attendancemanager-backend-1`)**: Python 3.12 FastAPI + Uvicorn (`--reload`) on `0.0.0.0:8000`.
- **Database (`attendancemanager-db-1`)**: PostgreSQL 16 Alpine (`5433:5432`), volume `attendancemanager_postgres_data`.
- **Network**: `attendancemanager_app_network`.

### Production Stack (`attendancemanager-prod`)
- **Frontend (`attendancemanager-prod-frontend-1`)**: Multi-stage Vite build served by `nginx:1.27-alpine` on port `80` (`VITE_API_BASE_URL=/api`). Proxies `/api/*` → `http://backend:8000/*` (stripping `/api/`).
- **Backend (`attendancemanager-prod-backend-1`)**: Multi-stage `python:3.12-slim` running as non-root `appuser` with `--workers 1` (required while `otp_store.py` uses in-memory storage). Port `8000` is internal only.
- **Database (`attendancemanager-prod-db-1`)**: PostgreSQL 16 Alpine (`5432` internal only), volume `attendancemanager_postgres_data_prod`.
- **Network**: `attendancemanager-prod_app_network`.

> **Important Android APK Notice:** The Kotlin Android app (`APK/` — AttendCrew) is maintained independently outside Docker and communicates directly with the configured production API URL (`https://app.aintsol.com/api/...`). Nginx's `/api/` → `backend:8000/` routing preserves all `/api/mobile/*` endpoints without changing the Android app.

---

## 2. Environment Files

| File | Purpose | Git Status |
| :--- | :--- | :--- |
| `.env.docker.example` | Safe template documenting all required variables | Tracked in Git |
| `.env.docker` | Local development Docker environment | Git-ignored (`chmod 600`) |
| `.env.docker.prod` | Production Docker environment | Git-ignored (`chmod 600`) |

### Preserved Keys vs. Separate Credentials
- **Must remain identical when migrating existing data**:
  - `PASSWORD_ENCRYPTION_KEY`: Required to decrypt existing `site_incharge` passwords in `users.encrypted_password`.
  - `SECRET_KEY`: Preserves JWT signing compatibility.
- **Must be separate per environment**:
  - `POSTGRES_PASSWORD` & `DATABASE_URL`: Use a distinct strong password in `.env.docker.prod`, URL-encoded inside `DATABASE_URL` pointing to `@db:5432/attendance_db`.
  - `SQL_ECHO=false` in production.
  - `PROD_VITE_API_BASE_URL=/api` vs. `DEV_VITE_API_BASE_URL=http://localhost:8000`.

---

## 3. Build, Start, Stop & Restart Commands

### Production (using helper scripts in `docker/scripts/`)
```bash
# Validate & start production
./docker/scripts/prod-start.sh

# Check status & health
./docker/scripts/prod-status.sh

# Restart backend & frontend (without touching db)
./docker/scripts/prod-restart.sh

# View logs (all or specific service: db | backend | frontend)
./docker/scripts/prod-logs.sh backend

# Stop production cleanly (NEVER removes volumes)
./docker/scripts/prod-stop.sh
```

### Raw Compose Commands
```bash
# Development
docker compose -f docker-compose.yml -f docker-compose.dev.yml --env-file .env.docker up -d --build
docker compose -f docker-compose.yml -f docker-compose.dev.yml --env-file .env.docker stop

# Production
docker compose -p attendancemanager-prod -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.docker.prod config -q
docker compose -p attendancemanager-prod -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.docker.prod up -d --build
```

> **Warning:** Never run `docker compose down -v` or `docker volume rm` against a live database volume.

---

## 4. Alembic Schema Migrations (Manual Only)

Migrations never run automatically on container startup:

```bash
# Check current revision
docker exec attendancemanager-prod-backend-1 alembic current

# Upgrade after taking a backup
./docker/scripts/prod-backup.sh
docker exec attendancemanager-prod-backend-1 alembic upgrade head
```

---

## 5. Backup & Recovery

Backups are stored in `./backups/` on the host (outside Docker volumes and git-ignored):

```bash
# Create & verify a timestamped custom-format backup (+ .sha256)
./docker/scripts/prod-backup.sh

# Restore into an EMPTY target database (requires typing RESTORE)
./docker/scripts/prod-restore.sh ./backups/attendance_db_prod_YYYYMMDD_HHMMSS.dump
```

If an accidental container or volume deletion occurs:
1. Recreate the empty `db` container (`up -d --wait db` with `attendancemanager-prod`).
2. Run `./docker/scripts/prod-restore.sh <latest-verified.dump>`.
3. Start `backend` and `frontend` (`./docker/scripts/prod-start.sh`).

---

## 6. Deployment & Code Update Procedure

1. Take a fresh backup: `./docker/scripts/prod-backup.sh`.
2. Pull/update application code on the host.
3. Rebuild and recreate application services only:
   ```bash
   docker compose -p attendancemanager-prod -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.docker.prod build backend frontend
   docker compose -p attendancemanager-prod -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.docker.prod up -d --no-deps --wait backend frontend
   ```
4. If new Alembic migrations exist, run `alembic upgrade head` explicitly.
5. Verify with `./docker/scripts/prod-status.sh`.

---

## 7. Security, External Integrations & Public Access Readiness

- **Container hardening**: Backend runs as non-root `appuser`, no `.env` files are baked into images, and `db` (`5432`) and `backend` (`8000`) are not published in production.
- **External integrations**:
  - **Cloudflare R2**: Configured via `R2_ENDPOINT`, `R2_ACCESS_KEY`, `R2_SECRET_KEY`, `R2_BUCKET`.
  - **Mailgun**: Configured via `MAILGUN_API_KEY`, `MAILGUN_DOMAIN`, `MAILGUN_FROM` for admin OTP emails.
  - **Google Maps**: `GOOGLE_MAPS_API_KEY` (backend `/geocode/*`) and `VITE_GOOGLE_MAPS_API_KEY` (browser maps). Restrict the browser `VITE_GOOGLE_MAPS_API_KEY` in Google Cloud Console using **HTTP referrers** (e.g. `https://app.aintsol.com/*`) and limit it to Maps JavaScript / Static Maps APIs.
- **DNS & HTTPS (Pending VPS Cutover)**: Do not expose port `80` publicly until your production domain DNS (`A`/`AAAA`) points to the VPS, firewall (`ufw`) allows only `22`, `80`, `443`, and TLS termination (e.g. Nginx + Certbot or Cloudflare/host reverse proxy) is configured.

---

## 8. Troubleshooting

- **Backend fails to start**: Check `./docker/scripts/prod-logs.sh backend` for missing `SECRET_KEY`, `PASSWORD_ENCRYPTION_KEY`, or `DATABASE_URL` mismatch.
- **502 Bad Gateway from Nginx**: Confirm `attendancemanager-prod-backend-1` is healthy (`./docker/scripts/prod-status.sh`).
- **CORS errors**: Update `CORS_ORIGINS` in `.env.docker.prod` and recreate `backend`.
