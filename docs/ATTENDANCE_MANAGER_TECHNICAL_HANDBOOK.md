# Attendance Manager & AttendCrew — Complete Technical Handover Handbook

**Project Name:** Attendance Manager (Web Admin Dashboard & Backend API)  
**Mobile Product:** AttendCrew (Android Application)  
**Repositories:** `WasimKaunain/AttendanceManager` (Main) & `WasimKaunain/AttendCrew` (`APK/`)  
**Version:** 1.0  
**Generation Date:** 2026-12-12  
**Intended Audience:** Software Engineering, DevOps, QA, and Technical Operations Teams  
**Confidentiality:** Internal Engineering Handover — Contains No Production Secrets or Credentials

---

## Revision History

| Version | Date | Author | Summary |
|---|---|---|---|
| 1.0 | 2026-12-12 | Engineering Handover | Initial comprehensive technical handbook covering backend, frontend, Android `AttendCrew`, security hardening, and VPS deployment automation |

---

# Part I — Product and System Overview

## Chapter 1: Introduction

### 1.1 Business Problem & Objectives
Construction workforce management requires accurate attendance tracking across dynamic, multi-site projects where connectivity is often intermittent and workers move between sites. **Attendance Manager** solves this with:
- Centralized project, site, geofence, worker, payroll, and reporting administration via a React web dashboard.
- An offline-first Android application (**AttendCrew**) with on-device **MobileFaceNet** face recognition, GPS geofencing, and guaranteed-delivery background synchronization.

### 1.2 Users & Roles
- **`admin`**: Full access to the Web Admin Dashboard and mobile admin site selection; manages projects, sites, workers, payroll, reports, diagnostics, R2 media, and `site_incharge` accounts (including audited `View Password`).
- **`site_incharge`**: Roaming field supervisor using `AttendCrew` to select an active construction site (subject to geofence validation), enroll worker faces, and record online/offline check-ins and check-outs.

### 1.3 Core Capabilities & Current Limitations
- **Supported**: Multi-project/multi-site circle and polygon geofencing, 1:N on-device face verification with ambiguity margin, offline Room outbox with WorkManager sync, failed-attempt audit logging, PDF/Excel reports, Cloudflare R2 media storage, and Mailgun admin OTP password reset.
- **Current Limitations**: In-memory OTP store (`otp_store.py`) and rate limiter (`rate_limiter.py`) require `--workers 1` in Uvicorn; legacy JWTs issued prior to Phase 5B.4 lack the `"pv"` claim until their 7-day expiry; Android Keystore and backup exclusion still require physical-device acceptance testing.

## Chapter 2: Product Architecture

```mermaid
flowchart LR
    Browser["Admin Browser"] -->|HTTPS :443| Caddy["Caddy 2.9 (172.19.0.5)"]
    Mobile["AttendCrew Android APK"] -->|HTTPS :443 /api/| Caddy
    Caddy -->|HTTP :80| Nginx["Frontend Nginx (172.19.0.4)"]
    Nginx -->|Static SPA| Browser
    Nginx -->|"/api/* -> /*"| Backend["FastAPI + Uvicorn (1 worker)"]
    Backend -->|SQLAlchemy / psycopg2| DB["PostgreSQL 16"]
    Backend -->|boto3 S3v4| R2["Cloudflare R2"]
    Backend -->|HTTPS REST| Mailgun["Mailgun API"]
    Backend -->|HTTPS REST| GMaps["Google Maps Geocoding/Places"]
```

---

# Part II — Technology Stack and Repository Organization

## Chapter 3: Technology Stack

| Layer | Technologies & Exact Versions (from Repo) | Responsibility |
|---|---|---|
| **Backend** | Python `3.12`, FastAPI `0.128.6`, Uvicorn `0.40.0`, SQLAlchemy `2.0.46`, Alembic `1.18.3`, `psycopg2-binary 2.9.11`, `python-jose 3.5.0`, `passlib[bcrypt] 1.7.4`, `bcrypt 4.0.1`, `cryptography 51.0.1`, `pillow 12.1.0`, `boto3 1.34.0`, `pandas 2.2.2`, `reportlab 4.4.10`, `openpyxl 3.1.5`, `pytz 2026.1.post1` | REST API, JWT auth, Fernet password encryption, upload validation, R2 storage, reports |
| **Frontend** | React `19.2.0`, Vite `7.3.1`, Tailwind CSS `3.4.1`, React Router `7.13.0`, TanStack React Query `5.90.21`, Axios `1.13.5`, MUI `7.3.7`, Recharts `3.7.0`, Leaflet `1.9.4`, `@vis.gl/react-google-maps 1.7.1`, `jwt-decode 4.0.0` | Admin SPA, charts, interactive map geofence picker, Excel/PDF exports |
| **Android (`APK/`)** | Kotlin `2.0.21`, AGP `8.13.2`, `minSdk 23`, `targetSdk 36`, Jetpack Compose BOM `2024.09.00`, Retrofit `2.9.0`, Room `2.6.1`, SQLCipher `4.5.4`, WorkManager `2.9.0`, CameraX `1.3.4`, ML Kit Face Detection `16.1.5`, TensorFlow Lite `2.14.0` | Field camera capture, MobileFaceNet 1:N matching, encrypted Room + Keystore JWT, outbox sync |
| **Database & Infra** | PostgreSQL `16-alpine`, Nginx `1.27-alpine`, Caddy `2.9-alpine`, Docker Engine, Docker Compose `v2` | Persistence, reverse proxy, TLS termination, container orchestration |

## Chapter 4: Repository Structure & Git Workflow

The workspace contains **two independent Git repositories**:
- **Parent (`WasimKaunain/AttendanceManager`)**:
  - `backend/` — FastAPI application (`app/`), Alembic (`alembic/`), tests (`tests/`), `Dockerfile`, `requirements.txt`.
  - `admin-dashboard/` — React SPA (`src/`), `Dockerfile`, `nginx.conf`, `15-trusted-edge-proxies.sh`, `package.json`.
  - `deploy/` — Production VPS automation (`bootstrap-vps.sh`, `configure.sh`, `deploy.sh`, `update.sh`, `pull-source.sh`, `backup.sh`, `restore.sh`, `rollback.sh`, `status.sh`, `logs.sh`, `restart.sh`, `stop.sh`, `doctor.sh`, `lib/common.sh`, `caddy/Caddyfile`).
  - `docker/scripts/` — Local production Compose helper scripts.
  - `docs/` — `privacy-policy.md`, `VPS_DEPLOYMENT_RUNBOOK.md`, `ATTENDANCE_MANAGER_TECHNICAL_HANDBOOK.md`, `ATTENDANCE_MANAGER_TECHNICAL_HANDBOOK.pdf`.
  - `Restore/` — Untracked & git-ignored legacy Hostinger archive.
- **Nested (`APK/`, `WasimKaunain/AttendCrew`)**: Independent `.git` directory ignored by root `.gitignore`.
- **Branching Workflow**: Development and testing happen on `feature/antigravity-development`; approved changes merge via Pull Request into `main`; production VPS deployments accept `main` exclusively.

---

# Part III — Backend Engineering

## Chapter 5: Backend Architecture
- Entry point: `backend/app/main.py` (`create_app()`), loads centralized environment via `app.core.config.load_environment()`, configures `CORSMiddleware`, disables `/docs`, `/redoc`, and `/openapi.json` whenever `ENVIRONMENT` is `production`/`prod` or ambiguous, and registers 15 routers.
- Shared database session: `app/db/session.py` defines `engine`, `SessionLocal`, and the single shared `get_db()` dependency reused by `app/core/dependencies.py` and all DB-backed routers.

## Chapter 6: Backend Module Reference
- `app/core/config.py`: Resolves `backend/.env` relative to `__file__` without overriding process-level environment variables.
- `app/core/security.py`: Fail-fast `SECRET_KEY` validation (rejects missing/empty/`CHANGE_THIS_LATER`), `HS256` JWT creation (7-day expiry), bcrypt hashing (`CryptContext`), and `password_fingerprint()`.
- `app/core/password_encryption.py`: Fernet encryption/decryption for `site_incharge` passwords (`PASSWORD_ENCRYPTION_KEY`).
- `app/core/rate_limiter.py`: Thread-safe `SlidingWindowRateLimiter` with periodic expired-bucket eviction, SHA-256 account-key hashing, and trusted-proxy `X-Forwarded-For` extraction (`TRUSTED_PROXY_CIDRS`).
- `app/core/dependencies.py`: `get_current_user()` decodes JWT and calls `get_active_db_user()`, caching `_db_user` per request.
- `app/services/upload_validation.py`: Enforces `MAX_UPLOAD_BYTES` (default 10 MB, hard cap 25 MB), Pillow format/MIME match (`JPEG`/`PNG`/`WEBP`), dimension/pixel limits (`4096x4096`, `16 MP`), decompression-bomb protection, full pixel decode (`load()`), and safe UUID filename generation.
- `app/services/r2.py`, `image_service.py`, `image_service_failed.py`, `worker_photo_service.py`: Cloudflare R2 S3v4 client, compressed attendance/failed-attempt JPEG uploads, and 300-second presigned URLs.
- `app/services/geofence.py`, `face_service.py`, `otp_store.py`, `email_service.py`, `debug_logger.py`, `audit_service.py`, `diagnostics_service.py`, `report_service.py`: Domain services.

## Chapter 7: API Reference

| Functional Group | Key Endpoints | Auth & Roles | Notes |
|---|---|---|---|
| **Health & Timezone** | `GET /`, `GET /timezone/detect`, `GET /timezone/list` | Public | Health returns `{"status":"ok"}` |
| **Auth & OTP** | `POST /auth/login`, `/forgot-password`, `/verify-otp`, `/reset-password` | Public (Rate-limited) | Generic `200` on forgot-password; `"pv"` claim revokes old JWTs on reset |
| **Users** | `GET/POST /users`, `PATCH/DELETE /users/{id}`, `GET /users/{id}/password` | `admin` | `View Password` sets `Cache-Control: no-store`, `Pragma: no-cache`, and logs audit |
| **Projects & Sites** | `POST/GET/PUT/PATCH/DELETE /projects/*`, `/sites/*`, `GET /projects/{id}/summary`, `GET /sites/by-project/{id}` | `admin` | Summary and site-by-project require active `admin` |
| **Geocode** | `GET /geocode/{autocomplete,place,reverse,search}` | `admin` + Rate-limited | Proxies Google Maps (`60 req / 60s`) |
| **Workers & Assets** | `POST/GET/PATCH/DELETE /workers/*`, `GET /workers/{id}/photo`, `GET/POST/DELETE /workers/{id}/assets`, `GET/POST/DELETE /workers/{id}/payroll*`, `POST /workers/bulk-validate`, `POST /workers/bulk-create` | `admin` (except `photo`: `admin` or authorized `site_incharge`) | Strict asset prefix & upload validation |
| **Attendance, Shifts, Dashboard, Reports, Audit, Diagnostics, Media** | `GET /attendance/`, `/shifts/*`, `/dashboard/*`, `/audit-logs/`, `/diagnostics/*`, `POST /reports/generate`, `GET/DELETE /admin/media` | `admin` | PDF/Excel reports, R2 browser, face/geofence logs |
| **Mobile (AttendCrew)** | `GET /mobile/v2/sites`, `POST /mobile/v2/select-site`, `GET /mobile/sync/workers`, `GET /mobile/sync/site`, `POST /mobile/enroll-face/{id}`, `POST /mobile/check-in`, `POST /mobile/check-out`, `POST /mobile/offline/check-in`, `POST /mobile/offline/check-out`, `POST /mobile/offline/selfie`, `GET /mobile/workers/{id}/photo`, `/mobile/dashboard/*`, `/mobile/site-*` | `admin` or `site_incharge` (`require_mobile_user` / `_unscoped`) | Roaming workers/supervisors; offline endpoints return `MobileOfflineSyncResponse` |

## Chapter 8: Authentication and Authorization
- **JWT**: `HS256`, 7-day `exp`, claims: `sub`, `role`, `name`, `pv` (16-char SHA-256 of `password_hash`), plus optional `site_id`/`selected_site_id`/`site_name`.
- **DB Validation**: Every protected endpoint runs `get_active_db_user()` inside `get_current_user()`, rejecting deleted (`401`), inactive (`401`), role-changed (`403`), and password-reset (`401`) accounts immediately.
- **OTP Security**: `otp_store.py` uses `secrets.randbelow(1_000_000):06d`, `threading.Lock()`, `hmac.compare_digest()`, 10-minute TTL, and 5-attempt lockout.

## Chapter 9: Business Logic
- **Roaming Model**: Workers and supervisors are **not** permanently bound to a site by default. Supervisors select active sites via `POST /mobile/v2/select-site` (validated against `db_user.site_id` only if explicitly assigned, plus physical geofence check).
- **Attendance & Worker Lifecycle**: Active-worker (`is_deleted == False`, `status == "active"`) checks return `403` on online and offline check-in, check-out, and face enrollment. Failed face/geofence attempts are persisted in `face_logs` / `geofence_logs` and never converted into `AttendanceRecord` rows.

## Chapter 10: Database Design

```mermaid
erDiagram
    projects ||--o{ sites : contains
    projects ||--o{ workers : assigns
    projects ||--o{ shifts : defines
    projects ||--o{ attendance_records : tracks
    sites ||--o{ attendance_records : check_in_out
    workers ||--o{ attendance_records : logs
    workers ||--o{ payroll_entries : has
```

**Tables (11 total; current Alembic head: `c3d4e5f6a7b8`)**:
- `users`, `projects`, `sites`, `shifts`, `workers`, `attendance_records` (unique `device_attendance_id`, `check_out_device_attendance_id`), `payroll_entries`, `audit_logs`, `geofence_logs` (unique `device_attendance_id`), `face_logs` (unique `device_attendance_id`), `reportlog`.
- Key recent migrations: `a1b2c3d4e5f6` (encrypted password backfill), `b2c3d4e5f6a7` (drop `plain_password`), `c3d4e5f6a7b8` (sync idempotency columns).

---

# Part IV — Frontend Engineering (`admin-dashboard/`)

## Chapter 11: Frontend Architecture
- Built with **React 19.2**, **Vite 7.3**, and **Tailwind CSS 3.4** (`admin-dashboard/src/`).
- Uses **React Router 7.13** for SPA routing, **TanStack React Query 5.90** for server state caching, **Axios 1.13** (`src/core/api/axios.js`) with automatic `Authorization: Bearer <token>` injection, and `react-hot-toast` for notifications.

## Chapter 12: Frontend Modules and Pages
Modules under `src/modules/`: `auth`, `dashboard`, `projects`, `sites` (including `MapPickerModal.jsx` calling authenticated `/geocode/*` via `api.get`), `workers`, `attendance`, `reports`, `users` (including `View Password` dialog clearing plaintext state on close/switch/logout), `shifts`, `audit-logs`, `diagnostics`, `media_repository`, `data_management`, `administration`.

## Chapter 13: Frontend Development and Build
- Development: `cd admin-dashboard && npm install && npm run dev` (port `5173`, `VITE_API_BASE_URL=http://localhost:8000`).
- Production build: `npm run build` outputs to `admin-dashboard/dist/`, served by `nginx:1.27-alpine` (`admin-dashboard/nginx.conf`) which rewrites `/api/(.*)` to `/$1` for FastAPI.

---

# Part V — Android `AttendCrew` Engineering (`APK/`)

## Chapter 14: Android Architecture
- Kotlin + Jetpack Compose (`minSdk 23`, `targetSdk 36`, `versionCode 9`, `versionName 1.2.1`).
- Networking: `RetrofitInstance.kt` (`BuildConfig.API_BASE_URL`: `https://app.aintsol.com/api/` in release, local LAN URL in debug) + `AuthInterceptor.kt` (attaches Bearer JWT and clears session on `401`).

## Chapter 15: Android Application Workflow
- `MainActivity.kt` + `AppNavGraph.kt` -> `LoginScreen.kt` -> `AdminSiteSelectionScreen.kt` (V2 site selection + `SiteSyncer` + `WorkerSyncer`) -> `DashboardScreen.kt` -> `CameraScreen.kt` (check-in/out) & `DebugFaceTestScreen.kt` (debug-only 1:N testing without mutating attendance).

## Chapter 16: Face Recognition Architecture
1. **Detection & Multi-Face Rejection**: ML Kit (`FaceDetectorHelper.kt` / `FaceAnalyzer.kt`) detects faces; multiple faces (`> 1`) are rejected **before** embedding generation.
2. **Embedding**: `FaceEmbeddingManager.kt` crops/aligns and runs **MobileFaceNet TFLite** (`192`-dim float vector).
3. **1:N Matching (`FaceMatcher.kt`)**: Compares captured embedding against **all** active enrolled workers in Room (`evaluateTargetMatch`):
   - Multiple candidates: requires selected worker to be best match, `bestScore >= 0.78f` (`DEFAULT_MATCH_THRESHOLD`), and `bestScore - secondBestScore >= 0.06f` (`DEFAULT_MIN_MARGIN`).
   - Single candidate: requires `bestScore >= 0.82f` (`DEFAULT_SINGLE_CANDIDATE_THRESHOLD`).
4. **Authorization**: Failed matches enqueue a `localVerified = false` outbox event (never converted into successful attendance).

## Chapter 17: Offline-First Attendance & Synchronization
1. `CameraScreen.kt` generates `deviceAttendanceId` (UUID) and `deviceTimeUtc = Instant.now().toString()` (ISO-8601 UTC `Z`), saves compressed photo, and inserts `AttendanceOutboxEntity` (`status = "new"`).
2. `WorkScheduler.kt` schedules `AttendanceSyncWorker` (15-min periodic + one-time `NetworkType.CONNECTED`, 30s exponential backoff).
3. `OutboxSyncProcessor.kt`: Recovers stale `in_flight` rows (`> 5 min`), claims rows atomically, uploads via `ApiService`, and validates `MobileOfflineSyncResponse`:
   - `2xx` + `persisted == true` + matching `deviceAttendanceId` + valid `outcome` -> `status = "synced"`, deletes local photo.
   - `401` -> `status = "failed"`, `SyncOutcome.AUTH_EXPIRED`.
   - `408` / `429` / `5xx` / network error -> `status = "failed"` (retryable).
   - Other `4xx` (including `403` inactive/deleted worker or `400` invalid timestamp) -> `status = "rejected"` (retains local photo & error).

## Chapter 18: Android Local Data & Security
- **Room (`AppDatabase.kt`, `version = 8`)**: Encrypted via **SQLCipher 4.5.4** (`DbKeyManager.kt` stores passphrase in `db_keys.xml`).
- **JWT Storage (`TokenManager.kt` + `TokenCipher.kt`)**: Encrypts JWTs using `AndroidKeyStore` (`AES/GCM/NoPadding`, 256-bit key, 12-byte IV, `"v1:<iv>:<ct>"`), safely migrates legacy plaintext `access_token` only after round-trip verification, and fails closed to `null` on missing/invalidated keys.
- **Backup Exclusions**: `AndroidManifest.xml` (`allowBackup="false"`, `fullBackupContent="false"`) and `data_extraction_rules.xml` (excludes `auth_prefs.xml`, `db_key_prefs.xml`, `db_keys.xml` from `<cloud-backup>` and `<device-transfer>`).

## Chapter 19: Android Build & Release
- Debug APK: `./APK/gradlew -p APK testDebugUnitTest assembleDebug`.
- Release AAB/APK: `./APK/gradlew -p APK bundleRelease` (requires `local.properties` upload keystore properties; never commit keystores or `local.properties`).

---

# Part VI — Infrastructure, Security, and Handover

## Chapters 20–23: Docker, Reverse Proxy, Automation & Storage
- **Compose files**: `docker-compose.yml` (base), `docker-compose.dev.yml` (local dev ports `5433`/`8000`/`5173`), `docker-compose.prod.yml` (`attendancemanager-prod`, internal `db`/`backend`, static frontend `172.19.0.4`), `docker-compose.vps.yml` (adds Caddy `172.19.0.5`, resets frontend host port, enforces `ENVIRONMENT=production` & `DB_SSLMODE=disable`).
- **Deployment scripts (`deploy/`)**: `bootstrap-vps.sh`, `pull-source.sh`, `configure.sh`, `deploy.sh`, `update.sh`, `backup.sh`, `restore.sh`, `rollback.sh`, `status.sh`, `doctor.sh`, `logs.sh`, `restart.sh`, `stop.sh`. Atomic release tracking in `.deploy-state/release-current.json` and `release-previous.json` (retains 1 previous image generation).

## Chapters 24–25: Security & Reliability Summary
- Active DB user/role/password-version (`"pv"`) checks on all protected routes; rate limiting on `/auth/*`, `/geocode/*`, and `/mobile/offline/*`; Pillow + MIME + pixel/size upload validation; strict offline timestamp bounds (`OFFLINE_MAX_FUTURE_SKEW_SECONDS=300`, `OFFLINE_MAX_AGE_DAYS=30`); R2 orphan cleanup on DB commit failure; production Swagger disabled (`404`).

## Chapters 26–30: Local Dev, Testing, Troubleshooting, Limitations & Handover Checklist
- **Local Dev**: Backend (`cd backend && python3 -m venv venv && pip install -r requirements.txt && uvicorn app.main:app --reload`), Frontend (`cd admin-dashboard && npm ci && npm run dev`), or Docker (`docker compose -f docker-compose.yml -f docker-compose.dev.yml --env-file .env.docker up -d`).
- **Automated Tests**: `82/82` backend unit tests (`backend/venv/bin/python -m unittest discover -s backend/tests -v`), `40/40` Android JVM unit tests (`./APK/gradlew -p APK testDebugUnitTest`), Vite production build, and isolated `am-vps-e2e` / `am-git-e2e` Docker deployment tests.
- **Handover Checklist**: Transfer GitHub repo access (`AttendanceManager`, `AttendCrew`), `PASSWORD_ENCRYPTION_KEY` & `SECRET_KEY` (if migrating existing DB), R2/Mailgun/Google Maps credentials, Android Play Store upload keystore, off-VPS database backups, and review `docs/VPS_DEPLOYMENT_RUNBOOK.md`.

---

## Appendices

### Appendix A: Glossary & Acronyms
- **Roaming Workforce**: Workers and supervisors are not permanently bound to a single site; supervisors select active sites via V2 site selection.
- **1:N Face Matching**: Comparing a captured face embedding against all active enrolled worker embeddings in Room, enforcing both absolute similarity (`0.78` / `0.82`) and second-best margin (`0.06`).
- **Outbox Pattern**: Local Room queue (`attendance_outbox`) decoupling attendance capture from background HTTP synchronization (`WorkManager`).
- **Fernet**: Symmetric authenticated encryption (`cryptography.fernet`) used for reversible `site_incharge` password storage.
