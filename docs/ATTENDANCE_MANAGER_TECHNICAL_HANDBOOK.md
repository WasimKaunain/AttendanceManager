# Attendance Manager & AttendCrew — Complete Technical Handover Handbook

**Project Name:** Attendance Manager (Web Admin Dashboard & Backend API)  
**Mobile Product:** AttendCrew (Android Application)  
**Repositories:** `WasimKaunain/AttendanceManager` (Main) & `WasimKaunain/AttendCrew` (`APK/`)  
**Version:** 2.1  
**Generation Date:** 2026-12-13  
**Intended Audience:** Software Engineering, DevOps, QA, Security, and Technical Operations Teams  
**Confidentiality:** Internal Engineering Handover — Contains No Secrets, Credentials, or Keys

---

## Revision History

| Version | Date | Author | Summary |
|---|---|---|---|
| 1.0 | 2026-12-12 | Engineering Handover | Initial overview handbook |
| 2.0 | 2026-12-12 | Engineering Handover | Expanded to implementation-level API, DB, Android, Docker, and deployment reference |
| 2.1 | 2026-12-13 | Engineering Handover | Full SOW traceability matrix, honest gap/discrepancy audit (`POST /attendance/check-in` absence, unused `shift_services.py`, absence of attendance alerts/external payroll), KSA PDPL regulatory considerations, secrets / backup / R2 / signing / incident-response handover, Android physical-device acceptance checklist, and vector diagrams |

---

# PART I — Product Overview and SOW

## Chapter 1: Introduction and Objectives

Construction workforce management requires verifiable attendance tracking across dynamic, multi-site projects where workers move between sites and cellular connectivity is intermittent. **Attendance Manager** and **AttendCrew** provide:
- A centralized **Web Admin Dashboard** (`admin-dashboard/`) for managing projects, sites, geofences (circle and polygon), shifts, workers, payroll advances/deductions, PDF/Excel reports, audit trails, diagnostics, and Cloudflare R2 media.
- A **FastAPI Backend** (`backend/`) backed by PostgreSQL 16, Alembic migrations, JWT authentication, reversible Fernet password storage for `site_incharge` accounts, and Cloudflare R2 object storage.
- An offline-first **Android Application** (`APK/`, **AttendCrew**) combining ML Kit face detection, MobileFaceNet TFLite 1:N face verification, SQLCipher-encrypted Room persistence, AndroidKeyStore JWT encryption, and WorkManager guaranteed-delivery synchronization.

## Chapter 2: Users, Roles and Roaming Business Rules

- **`admin`**: Full access to the Web Admin Dashboard and mobile admin/V2 endpoints. Manages projects, sites, workers, shifts, payroll entries, reports, diagnostics, R2 media, and `site_incharge` accounts (including audited `View Password`).
- **`site_incharge`**: Field supervisor operating `AttendCrew` to select an active construction site, enroll worker faces, and capture online/offline check-ins and check-outs.
- **Roaming Workforce Rule**: Workers and supervisors are **not** permanently bound to a single site by default. Supervisors select an active site via `POST /mobile/v2/select-site`. Only when `users.site_id` is explicitly populated on a `site_incharge` account does the backend restrict site selection and `GET /workers/{worker_id}/photo` access to that assigned site.
- **Failed-Attempt Preservation**: Failed face or geofence attempts are intentionally persisted (`local_verified=false` -> `face_logs` / `geofence_logs`) for audit and diagnostics, and are **never** converted into successful `AttendanceRecord` rows.

## Chapter 3: SOW Requirements Traceability and Implementation Status

Status labels used strictly across this handbook: **Implemented**, **Partially Implemented**, **Not Implemented**, **Planned**, **Optional**, **Not Verified**, **Not Applicable**.

| SOW Requirement | Implementation Area | Current Status | Evidence | Remaining Work |
|---|---|---|---|---|
| Android auth & role-based access | `APK/` + `backend/app/api/auth.py` | **Implemented** | `POST /auth/login`, `TokenManager`, `AuthInterceptor`, `get_active_db_user()` | Physical-device acceptance testing of Keystore & backup exclusion |
| Android GPS check-in/out & geofencing | `CameraScreen.kt`, `GeoFenceLocalChecker`, `geofence.py` | **Implemented** | Haversine circle & ray-casting polygon checks; online & offline endpoints | Overnight/cross-midnight check-outs not supported (same-day lookup) |
| Android offline attendance sync | `OutboxSyncProcessor.kt`, `WorkScheduler.kt`, `mobile.py` | **Implemented** | SQLCipher Room outbox, 15-min/one-time WorkManager, `OfflineSyncAckResponse`, 15 unit tests | Physical-device acceptance checklist execution |
| Shifts, overtime & grace periods | `shifts.py`, `shift_services.py`, `mobile.py`, `workers.py` | **Partially Implemented** | Shift CRUD exists; `total_hours` & `overtime_hours` computed at check-out using `Worker.daily_working_hours` | `shift_services.py` (`is_late`, `calculate_overtime`) is unused; `is_late` & `Shift.grace_period_minutes` / `overtime_threshold_hours` not wired; no overnight shift support |
| Web dashboard: projects, sites, geofences | `ProjectsPage.jsx`, `SitesPage.jsx`, `MapPickerModal.jsx` | **Implemented** | CRUD, archive/restore/force-delete, circle/polygon geofences, Google Maps picker | None |
| Web dashboard: users, workers, monitoring | `UsersPage.jsx`, `WorkersPage.jsx`, `AttendancePage.jsx` | **Implemented** | CRUD, bulk Excel import, View Password; `AttendancePage.jsx` monitors `GET /attendance/` | Remove dead `checkInMutation`/`checkOutMutation` in `attendance/hooks.js` (no backend `POST /attendance/check-in`) |
| Web dashboard: Excel/PDF reports & logs | `ReportsPage.jsx`, `AuditLogsPage.jsx`, `DiagnosticsPage.jsx` | **Implemented** | `POST /reports/generate` (`.xlsx`/`.pdf`), `/audit-logs/`, `/diagnostics/{face,geofence}-logs` | `/diagnostics/system-health` & `ApiErrorLogsPage.jsx` are `"Coming Soon"` stubs; dashboard refresh is manual (no polling/WS) |
| Cloud-hosted backend & scalable DB | `backend/`, `docker-compose*.yml`, `alembic/` | **Implemented** | FastAPI + PostgreSQL 16 + 25 Alembic migrations + R2 storage | Currently pinned to `--workers 1` due to in-memory OTP & rate-limiter stores |
| Notifications: late, missed, invalid alerts & admin alerts | `backend/`, `admin-dashboard/`, `APK/` | **Not Implemented** | Only Mailgun OTP reset emails (`email_service.py`) and an in-app Android dialog showing `unenrolledCount` exist | Build alert rules engine, scheduled missed-attendance job, FCM/email delivery, and admin notification feed |
| Security & KSA data-protection compliance | `TokenCipher`, `DbKeyManager`, `Fernet`, `Caddyfile` | **Partially Implemented** | Encryption in transit (TLS) & at rest (SQLCipher, Keystore, Fernet, bcrypt), RBAC, audit logs, upload validation | Formal KSA PDPL legal review, privacy notices, consent, retention/TTL automation, breach & DSR procedures (**Not Verified** legally) |
| Deliverables: APK, dashboard, backend, docs, manuals | `AttendanceManager`, `AttendCrew`, `docs/` | **Partially Implemented** | Codebases, technical handbook v2.1, and VPS runbook exist | Admin User Guide, Site Supervisor User Guide, and formal UAT/training sign-off |
| Testing & production VPS deployment | `backend/tests/`, `APK/src/test/`, `deploy/` | **Partially Implemented** | 82 backend tests, 40 Android JVM tests, Vite build, isolated Docker E2E pass; VPS scripts prepared | No actual VPS provisioned or live deployment performed; physical-device & UAT pending (**Not Verified**) |
| Optional: Face recognition | `FaceMatcher.kt`, `FaceEmbeddingManager.kt`, `mobile.py` | **Implemented** (Optional) | MobileFaceNet 192-dim 1:N matching (`0.78f`/`0.06f`/`0.82f`) + multi-face rejection | Physical-device acceptance testing |
| Optional: Payroll integration | `workers.py`, `PayrollEntry`, `WorkerProfilePage.jsx` | **Partially Implemented** (Optional) | Internal gross calculation + `advance`, `deduction`, `bonus`, `payment` ledger | No external payroll/ERP integration; `ot_multiplier` not applied in gross formula |
| Optional: iOS & Biometric/RFID hardware | N/A | **Not Implemented** (Optional) | Absent from both repositories | Out of current scope unless separately commissioned |

### 3.1 Future Attendance Notifications Outline (Planned)
Because late, missed, and invalid attendance alerts are **Not Implemented**, a future phase should add:
1. A persistent `notifications` table and `NotificationService` triggered on check-in (`is_late == True`), failed face/geofence attempts (`local_verified == False`), and a scheduled job checking active workers without check-in after `shift.start_time + shift.grace_period_minutes`.
2. Delivery channels: Firebase Cloud Messaging (`firebase-messaging` + `POST_NOTIFICATIONS` on Android), email digests via Mailgun, and a polling/SSE admin notification bell in `admin-dashboard/`.

## Chapter 4: System Architecture

```tikz
\begin{tikzpicture}[
  node distance=8mm and 10mm,
  box/.style={draw=accent!70!black, fill=codebg, rounded corners=3pt, minimum width=2.8cm, minimum height=0.85cm, align=center, font=\footnotesize},
  ext/.style={draw=gray!70!black, fill=white, dashed, rounded corners=3pt, minimum width=2.6cm, minimum height=0.8cm, align=center, font=\footnotesize},
  arr/.style={-{Stealth[length=2.2mm]}, thick, draw=accent!70!black}
]
  \node[box] (browser) {Admin Browser\\(React 19 SPA)};
  \node[box, below=of browser] (apk) {AttendCrew APK\\(Kotlin + TFLite)};
  \node[box, right=18mm of browser, yshift=-8mm] (caddy) {Caddy 2.9\\172.19.0.5 (:80/:443)};
  \node[box, right=16mm of caddy] (nginx) {Frontend Nginx\\172.19.0.4 (:80)};
  \node[box, right=22mm of nginx] (api) {FastAPI + Uvicorn\\--workers 1 (:8000)};
  \node[box, below=12mm of api] (db) {PostgreSQL 16\\(Named Volume)};
  \node[ext, right=14mm of api, yshift=13mm] (r2) {Cloudflare R2\\(S3v4 Media)};
  \node[ext, right=14mm of api] (mail) {Mailgun API\\(OTP Email)};
  \node[ext, right=14mm of api, yshift=-13mm] (maps) {Google Maps /\\Nominatim};

  \draw[arr] (browser) -- node[above, sloped, font=\scriptsize] {HTTPS} (caddy);
  \draw[arr] (apk) -- node[below, sloped, font=\scriptsize] {HTTPS /api/} (caddy);
  \draw[arr] (caddy) -- node[above, font=\scriptsize] {HTTP} (nginx);
  \draw[arr] (nginx) -- node[above, font=\scriptsize] {/api/* -> /*} (api);
  \draw[arr] (api) -- (db);
  \draw[arr] (api) -- (r2);
  \draw[arr] (api) -- (mail);
  \draw[arr] (api) -- (maps);
\end{tikzpicture}
```

---

# PART II — Technology and Repositories

## Chapter 5: Technology Stack

| Layer | Technologies & Exact Versions | Responsibility |
|---|---|---|
| **Backend** | Python `3.12`, FastAPI `0.128.6`, Uvicorn `0.40.0`, SQLAlchemy `2.0.46`, Alembic `1.18.3`, `psycopg2-binary 2.9.11`, `python-jose 3.5.0`, `passlib[bcrypt] 1.7.4`, `bcrypt 4.0.1`, `cryptography 51.0.1`, `pillow 12.1.0`, `boto3 1.34.0`, `pandas 2.2.2`, `reportlab 4.4.10`, `openpyxl 3.1.5`, `pytz 2026.1.post1`, `numpy` | REST API, JWT auth, Fernet password encryption, upload validation, R2 storage, PDF/Excel reports |
| **Frontend** | React `19.2.0`, Vite `7.3.1`, Tailwind CSS `3.4.1`, React Router `7.13.0`, TanStack React Query `5.90.21`, Axios `1.13.5`, Recharts `3.7.0`, `@vis.gl/react-google-maps 1.7.1`, `jwt-decode 4.0.0`, `xlsx`, `lucide-react`, `react-hot-toast` | Admin SPA, charts, interactive map geofence picker, Excel import/export |
| **Android (`APK/`)** | Kotlin `2.0.21`, AGP `8.13.2`, `compileSdk 36`, `minSdk 23`, `targetSdk 36`, `versionCode 9` (`1.2.1`), Compose BOM `2024.09.00`, Retrofit `2.9.0`, OkHttp `4.12.0`, Room `2.6.1`, SQLCipher `4.5.4`, `security-crypto 1.1.0-alpha06`, WorkManager `2.9.0`, CameraX `1.3.4`, ML Kit Face Detection `16.1.5`, TensorFlow Lite `2.14.0` | Field camera capture, MobileFaceNet 1:N matching, encrypted Room + Keystore JWT, outbox sync |
| **Database & Infra** | PostgreSQL `16-alpine`, Nginx `1.27-alpine`, Caddy `2.9-alpine`, Docker Engine, Docker Compose `v2` | Persistence, reverse proxy, TLS termination, container orchestration |

## Chapter 6: Repository Organization and Git Workflow

The workspace contains **two independent Git repositories**:
- **Parent (`WasimKaunain/AttendanceManager`)**: `backend/`, `admin-dashboard/`, `deploy/`, `docker/scripts/`, `docs/`, and untracked/git-ignored `Restore/`.
- **Nested (`APK/`, `WasimKaunain/AttendCrew`)**: Separate `.git` repository ignored by root `.gitignore`. Run Android Git commands via `git -C APK ...`.
- **Branching Policy**: Development occurs on `feature/antigravity-development`; approved changes merge via PR to `main`. Production VPS scripts (`deploy/lib/common.sh`) reject any branch other than `main` or any dirty working tree.

---

# PART III — Backend

## Chapter 7: Backend Startup and Request Lifecycle

1. `backend/app/main.py` calls `load_environment()` from `app/core/config.py`, loading `backend/.env` relative to `__file__` with `override=False` (process-level environment variables win).
2. `create_app()` evaluates `_is_docs_enabled()`: returns `False` whenever `ENVIRONMENT` or `APP_ENV` is `"production"` or `"prod"` (even if `ENABLE_DOCS=true`), else honors explicit `ENABLE_DOCS`, else enables docs only for `"development"`, `"dev"`, or `"local"`.
3. `CORSMiddleware` is configured from `CORS_ORIGINS` (or local/production defaults) and registers **15 routers** (`auth`, `projects`, `sites`, `workers`, `attendance`, `shifts`, `dashboard`, `audit_logs`, `geocode`, `users`, `mobile`, `reports`, `media_repository`, `timezone`, `diagnostics`) plus `GET /` (`{"status": "ok"}`).
4. On each request:
   - `app/core/rate_limiter.py` (on rate-limited routes) checks peer IP against `TRUSTED_PROXY_CIDRS`, walks `X-Forwarded-For` right-to-left to find the first untrusted client IP, and enforces `SlidingWindowRateLimiter` (`429` + `Retry-After`).
   - `app/db/session.py` supplies one request-scoped `Session` via `get_db()` (closed in `finally`).
   - `app/core/dependencies.py` (`get_current_user`) decodes the `HS256` JWT and calls `get_active_db_user()`, caching `_db_user` for the request.

## Chapter 8: Complete API Reference

### 8.1 Health, Timezone & Auth

| Method & Path | Auth / Rate Limit | Request Schema / Params | Response / Status Codes |
|---|---|---|---|
| `GET /` | Public | None | `{"status": "ok"}` (`200`) |
| `GET /timezone/detect` | Public | Query: `lat: float`, `lng: float` | `{"timezone": tz or "UTC"}` (`200`) |
| `GET /timezone/list` | Public | None | `{"timezones": pytz.all_timezones}` (`200`) |
| `POST /auth/login` | Public; `auth_login` (`20`/60s IP, `5`/60s acct) | `LoginRequest` (`username`, `password`, `login_as?`, `unscoped_site_incharge=False`) | `TokenResponse` (`access_token`, `token_type`, `role`, `site_id?`, `site_name?`, `selected_site_id?`, `selected_site_name?`); `401`/`403` |
| `POST /auth/forgot-password` | Public; `auth_forgot_password` (`15`/300s IP, `5`/300s acct) | `ForgotPasswordRequest` (`email: EmailStr`) | Generic `{"message": ...}` (`200`); `500` on Mailgun error |
| `POST /auth/verify-otp` | Public; `auth_verify_otp` (`15`/300s IP, `5`/300s acct) | `VerifyOTPRequest` (`email: EmailStr`, `otp: str[6..6]`) | `{"message": "OTP verified"}` (`200`); `400` |
| `POST /auth/reset-password` | Public; `auth_reset_password` (`15`/300s IP, `5`/300s acct) | `ResetPasswordRequest` (`email: EmailStr`, `otp: str[6..6]`, `new_password: str[min 6]`) | `{"message": "Password reset successfully"}` (`200`); `400`/`404` |

### 8.2 Users, Projects, Sites & Shifts (Admin)

| Method & Path | Auth | Request Schema / Params | Response / Status Codes |
|---|---|---|---|
| `GET /users` | `require_admin` | None | `list[UserResponse]` (`200`) |
| `POST /users` | `require_admin` | `UserCreate` (`employee_name?`, `username`, `email?`, `role`, `site_id?`, `status="active"`, `password: str[min 6]`) | `UserResponse` (`200`); `400` |
| `PATCH /users/{user_id}` | `require_admin` | `UserUpdate` (all optional) | `UserResponse` (`200`); `400`/`403`/`404` |
| `GET /users/{user_id}/password` | `require_admin` | Path: `user_id: UUID` | `UserPasswordResponse` (`user_id`, `username`, `password`) + `Cache-Control: no-store`, `Pragma: no-cache`; `403`/`404`/`500` |
| `DELETE /users/{user_id}` | `require_admin` | Path: `user_id: UUID` | `{"message": "User deleted successfully"}`; `403`/`404` |
| `POST /projects/` | `require_admin` | `ProjectCreate` (`name`, `code`, `description?`, `client_name?`, `start_date?`, `end_date?`, `status="active"`) | `ProjectResponse`; `400` |
| `GET /projects/` | `require_admin` | Query: `include_deleted=False` | `list[Project]` |
| `GET /projects/{project_id}/summary` | `require_admin` | Path: `project_id: str` | `{"project", "total_sites", "total_workers", "total_attendance"}`; `404` |
| `PUT /projects/{project_id}` | `require_admin` | `ProjectUpdate` | `ProjectResponse`; `400`/`404` |
| `PUT /projects/{project_id}/status` | `require_admin` | Query: `status: str` | `{"message", "old_status", "new_status", "end_date"}`; `400`/`404` |
| `PATCH /projects/{project_id}/archive` | `require_admin` | Path: `project_id: str` | `{"message": "Project archived successfully"}`; `400`/`404` |
| `PATCH /projects/{project_id}/restore` | `require_admin` | Path: `project_id: str` | `{"message": "Project restored successfully"}`; `400`/`404` |
| `DELETE /projects/{project_id}/force-delete` | `require_admin` | Path: `project_id: str` | `{"message": "Project permanently deleted"}`; `404` |
| `POST /sites/` | `require_admin` | `SiteCreate` (`name`, `project_id: UUID`, `address?`, `latitude`, `longitude`, `geofence_radius=200`, `boundary_type="circle"`, `polygon_coords?`, `status="active"`, `timezone`) | `SiteResponse`; `400` |
| `GET /sites/` | `require_admin` | Query: `include_deleted=False` | `list[Site]` |
| `GET /sites/by-project/{project_id}` | `require_admin` | Path: `project_id: UUID` | `list[Site]` |
| `GET /sites/{site_id}` | `require_admin` | Path: `site_id: UUID` | `SiteResponse`; `404` |
| `PATCH /sites/{site_id}` | `require_admin` | `SiteUpdate` | `SiteResponse`; `404` |
| `PATCH /sites/{site_id}/archive` | `require_admin` | Path: `site_id: UUID` | `ActionResponse`; `400`/`404` |
| `PATCH /sites/{site_id}/restore` | `require_admin` | Path: `site_id: UUID` | `ActionResponse`; `400`/`404` |
| `DELETE /sites/{site_id}/force-delete` | `require_admin` | `ForceDeleteRequest` (`reason: str[min 5]`, `confirmation: str`) | `{"message": "Site permanently deleted"}` (declared `response_model=SiteResponse`); `400`/`404` |
| `POST /shifts/` | `require_admin` | `ShiftCreate` (`name`, `start_time: time`, `end_time: time`, `grace_period_minutes=15`, `overtime_threshold_hours=8.0`, `project_id: UUID`) | `ShiftResponse` |
| `GET /shifts/` | `require_admin` | None | `list[Shift]` |
| `PUT /shifts/{shift_id}` | `require_admin` | `ShiftCreate` | `ShiftResponse`; `404` |
| `DELETE /shifts/{shift_id}` | `require_admin` | Path: `shift_id: UUID` | `{"message": "Shift deleted successfully"}`; `404` |

### 8.3 Workers, Payroll, Attendance, Dashboard, Reports, Audit, Diagnostics, Geocode & Media

> **Discrepancy Resolved (`attendance.py`)**: `backend/app/api/attendance.py` only implements `GET /attendance/`. `POST /attendance/check-in` and `POST /attendance/check-out` do **not** exist in the backend; check-in and check-out are implemented exclusively under `/mobile/*`.

| Method & Path | Auth / Rate Limit | Request Schema / Params | Response / Status Codes |
|---|---|---|---|
| `POST /workers/` | `require_admin` | `WorkerCreate` (`full_name`, `mobile: 10 digits`, `id_number`, `project_id`, `site_id`, `shift_id?`, `role`, `type`, rates, `status="active"`) | `WorkerResponse`; `400` |
| `GET /workers/` | `require_admin` | Query: `include_deleted=False`, `project_id?`, `site_id?` | `list[WorkerResponse]` (with `photo_signed_url`) |
| `GET /workers/template-excel` | `require_admin` | None | `StreamingResponse` (`.xlsx`) |
| `POST /workers/bulk-validate` | `require_admin` | `WorkerBulkRequest` (`rows`, `project_id?`, `site_id?`) | `{"valid", "invalid"}`; `400` |
| `POST /workers/bulk-create` | `require_admin` | `WorkerBulkRequest` | `{"created", "failed"}`; `400` |
| `GET /workers/{worker_id}` | `require_admin` | Path: `worker_id: str` | `WorkerResponse`; `404` |
| `PATCH /workers/{worker_id}` | `require_admin` | `WorkerUpdate` | `WorkerResponse`; `404` |
| `DELETE /workers/{worker_id}` | `require_admin` | Path: `worker_id: str` | `{"message": "Worker deleted successfully"}`; `404` |
| `PATCH /workers/{worker_id}/archive` | `require_admin` | `ArchiveRequest` (`reason: str[min 5]`) | `ActionResponse`; `400`/`404` |
| `PATCH /workers/{worker_id}/restore` | `require_admin` | Path: `worker_id: str` | `ActionResponse`; `400`/`404` |
| `DELETE /workers/{worker_id}/force-delete` | `require_admin` | `ForceDeleteRequest` (`reason`, `confirmation`) | `ActionResponse`; `400`/`404` |
| `GET /workers/{worker_id}/photo` | `get_current_user` (`admin` or assigned `site_incharge`) | Path: `worker_id: str` | `{"url": presigned_url}`; `403`/`404` |
| `GET /workers/{worker_id}/assets` | `require_admin` | Path: `worker_id: str` | `{"prefix", "files"}`; `404` |
| `POST /workers/{worker_id}/assets` | `require_admin` | Multipart `file: UploadFile` | `{"message", "key", "name", "content_type"}`; `400`/`404`/`413`/`415` |
| `DELETE /workers/{worker_id}/assets` | `require_admin` | Query: `key: str` | `{"message": "File deleted successfully"}`; `403`/`404`/`500` |
| `GET /workers/{worker_id}/attendance-summary` | `require_admin` | Path: `worker_id: str` | `{"present_days", "absent_days", "total_hours"}` |
| `GET /workers/{worker_id}/attendance-insight` | `require_admin` | Query: `year?`, `month?` | `{"stat_pills", "monthly_trend", "heatmap", "heatmap_label"}` |
| `GET /workers/{worker_id}/payroll` | `require_admin` | Query: `year?`, `month?` | Payroll summary dict; `404` |
| `POST /workers/{worker_id}/payroll/entries` | `require_admin` | Body: `dict` (`entry_type`, `amount`, `date`, `note?`, `year?`, `month?`) | Entry dict; `400`/`404` |
| `DELETE /workers/{worker_id}/payroll/entries/{entry_id}` | `require_admin` | Path: `worker_id`, `entry_id` | `{"message": "Entry deleted"}`; `404` |
| `GET /attendance/` | `require_admin` | None | `list[AttendanceResponse]` |
| `GET /dashboard/stats` | `require_admin` | None | `{"activeProjects", "activeSites", "totalWorkers", "presentToday", "todayStatus"}` |
| `GET /dashboard/weekly-attendance` | `require_admin` | None | `list[{"day", "date", "present", "absent"}]` |
| `GET /dashboard/recent-activity` | `require_admin` | None | `list[dict]` (limit 5) |
| `POST /reports/generate` | `require_admin` | `ReportRequest` (`report_type`, `filters?`, `format="excel"`) | `FileResponse` (`.pdf` or `.xlsx`); `400` |
| `GET /audit-logs/` | `require_admin` | Query: `action?`, `entity_type?`, `performed_by_name?`, `performed_by_role?`, `start_date?`, `end_date?`, `page=1`, `limit=20` | `list[AuditLogResponse]` |
| `GET /diagnostics/face-logs` | `require_admin` | Query: `search?`, `worker_name?`, `site_name?`, `event_type?`, `result?`, `start_date?`, `end_date?`, `page=1`, `limit=20` | `FaceLogListResponse` |
| `GET /diagnostics/geofence-logs` | `require_admin` | Query: same filters as `face-logs` | `GeofenceLogListResponse` |
| `GET /diagnostics/system-health` | `require_admin` | None | `{"status": "ok", "message": "System Health API coming soon."}` |
| `GET /geocode/autocomplete` | `require_admin`; `geocode` (`60`/60s IP) | Query: `q: str[min 2]` | `list[{"place_id", "description"}]`; `500` |
| `GET /geocode/place` | `require_admin`; `geocode` (`60`/60s IP) | Query: `place_id: str` | `{"lat", "lng", "address"}`; `500` |
| `GET /geocode/reverse` | `require_admin`; `geocode` (`60`/60s IP) | Query: `lat: float`, `lon: float` | `{"display_name"}` or Nominatim JSON |
| `GET /geocode/search` | `require_admin`; `geocode` (`60`/60s IP) | Query: `q: str[min 3]` | Nominatim JSON list |
| `GET /admin/media` | `require_admin` | Query: `prefix=""`, `search=""`, `continuation_token?` | `MediaListResponse` (`current_prefix`, `folders`, `files`, `next_token`) |
| `DELETE /admin/media` | `require_admin` | Query: `key: str` | `{"message": "File deleted successfully"}`; `500` |

### 8.4 Mobile API (`app/api/mobile.py` — Prefix `/mobile`)

| Method & Path | Auth / Rate Limit | Request Schema / Params | Response / Status Codes |
|---|---|---|---|
| `GET /mobile/admin/sites` | `require_admin` | None | `list[MobileSiteOption]` |
| `POST /mobile/admin/select-site` | `require_admin` | `AdminSelectSiteRequest` (`site_id: UUID`, `latitude`, `longitude`) | `AdminSelectSiteResponse`; `403`/`404` |
| `GET /mobile/v2/sites` | `require_mobile_user_unscoped` | None | `list[MobileSiteOption]` |
| `POST /mobile/v2/select-site` | `require_mobile_user_unscoped` | `AdminSelectSiteRequest` | `AdminSelectSiteResponse` (re-issues site-scoped JWT); `403`/`404` |
| `GET /mobile/dashboard/stats` | `require_mobile_user` | None | Site stats dict; `400` |
| `GET /mobile/dashboard/weekly` | `require_mobile_user` | None | 7-day list; `400` |
| `GET /mobile/dashboard/recent-activity` | `require_mobile_user` | None | Recent 8 records list; `400` |
| `GET /mobile/site-workers` | `require_mobile_user` | Query: `search?`, `status?` | Workers + `today_status` (salary fields exposed only to `admin`); `400` |
| `GET /mobile/workers` | `require_mobile_user` | Query: `search?` | `list[MobileWorkerResponse]` |
| `GET /mobile/workers/{worker_id}/photo` | `require_mobile_user` | Path: `worker_id: str` | `MobileWorkerPhotoResponse` (`url`); `404` |
| `GET /mobile/site-attendance` | `require_mobile_user` | Query: `worker_name?`, `date_from?`, `date_to?`, `sort_order="desc"` | List of attendance dicts; `400` |
| `GET /mobile/workers/{worker_id}/attendance` | `require_mobile_user` | Query: `date_from?`, `date_to?` | List of attendance dicts; `404` |
| `GET /mobile/sync/workers` | `require_mobile_user` | Query: `updated_after?`, `include_embeddings=True` | `{"count", "workers", "active_worker_ids"}` |
| `GET /mobile/sync/site` | `require_mobile_user` | None | `{"site": {...}}`; `404` |
| `POST /mobile/verify-geofence` | `require_mobile_user` | `LocationRequest` (`latitude`, `longitude`) | `GeofenceResponse` (`inside`, `site_id?`, `site_name?`) |
| `POST /mobile/enroll-face/{worker_id}` | `require_mobile_user` | Form: `embedding: str` (JSON, min_len 64), File: `photo` | `FaceEnrollResponse`; `400`/`403`/`404`/`413`/`415` |
| `POST /mobile/check-in` | `require_mobile_user` | Form: `worker_id`, `latitude`, `longitude`, `embedding`, File: `photo` | `MobileAttendanceResponse`; `400`/`403`/`404`/`413`/`415` |
| `POST /mobile/check-out` | `require_mobile_user` | Form: `worker_id`, `latitude`, `longitude`, `embedding`, File: `photo` | `MobileAttendanceResponse`; `400`/`403`/`413`/`415` |
| `POST /mobile/offline/check-in` | `require_mobile_user`; `mobile_offline_sync` (`120`/60s IP) | Form: `worker_id`, `latitude`, `longitude`, `device_time_utc`, `local_verified: bool`, `similarity_score?`, `threshold?`, `device_attendance_id?`, File: `photo?` | `MobileOfflineSyncResponse` (`persisted`, `outcome`, `device_attendance_id`, `attendance_id?`, `date?`); `400`/`403`/`404`/`413`/`415`/`500` |
| `POST /mobile/offline/check-out` | `require_mobile_user`; `mobile_offline_sync` (`120`/60s IP) | Form: same as `/offline/check-in` | `MobileOfflineSyncResponse`; `400`/`403`/`404`/`413`/`415`/`500` |
| `POST /mobile/offline/selfie` | `require_mobile_user` | Form: `attendance_id`, `mode` (`Checkin` or `Checkout`), File: `photo` | `{"message": "Selfie uploaded", "object_key"}`; `400`/`403`/`404`/`413`/`415`/`500` |

## Chapter 9: Authentication and Authorization

```tikz
\begin{tikzpicture}[
  node distance=7mm and 14mm,
  actor/.style={draw=accent!70!black, fill=codebg, rounded corners=2pt, minimum width=2.8cm, minimum height=0.7cm, align=center, font=\footnotesize\bfseries},
  msg/.style={-{Stealth[length=2mm]}, thick, draw=accent!70!black}
]
  \node[actor] (c) {Client\\(Web / APK)};
  \node[actor, right=16mm of c] (dep) {FastAPI Auth\\(dependencies.py)};
  \node[actor, right=16mm of dep] (db) {PostgreSQL\\(users table)};

  \draw[msg] ([yshift=-10mm]c.south) -- node[above, font=\scriptsize] {POST /auth/login} ([yshift=-10mm]dep.south);
  \draw[msg] ([yshift=-16mm]dep.south) -- node[above, font=\scriptsize] {bcrypt + active check} ([yshift=-16mm]db.south);
  \draw[msg] ([yshift=-22mm]dep.south) -- node[above, font=\scriptsize] {JWT (sub,role,pv,7d)} ([yshift=-22mm]c.south);

  \draw[msg] ([yshift=-31mm]c.south) -- node[above, font=\scriptsize] {Bearer JWT} ([yshift=-31mm]dep.south);
  \draw[msg] ([yshift=-37mm]dep.south) -- node[above, font=\scriptsize] {get\_active\_db\_user()} ([yshift=-37mm]db.south);
  \draw[msg] ([yshift=-43mm]dep.south) -- node[above, font=\scriptsize] {401/403 on inactive/role/pv} ([yshift=-43mm]c.south);
\end{tikzpicture}
```

- **JWT Claims (`app/core/security.py`)**: `HS256`, 7-day (`10080` min) `exp`, `sub` (User UUID), `role`, `name`, `pv` (first 16 hex chars of SHA-256 of `password_hash`), plus optional `site_id`/`selected_site_id`/`site_name`.
- **OTP Password Reset (`otp_store.py`)**: 6-digit `secrets.randbelow(1_000_000):06d`, 10-minute TTL, 5-attempt lockout, `hmac.compare_digest()`, single-use `consume_otp()`, sent via Mailgun (`email_service.py`). Resetting updates `password_hash`, immediately revoking prior JWTs via `"pv"` mismatch.
- **View Password (`GET /users/{user_id}/password`)**: Rejects `admin` targets (`403`), decrypts `encrypted_password` via `Fernet`, writes an `AuditLog` (without the password), and returns `Cache-Control: no-store` and `Pragma: no-cache`.

## Chapter 10: Core Business Logic — Shifts, Overtime, Payroll & Timezones

### 10.1 Shifts, Grace Periods & Overtime (Actual Implementation)
- **Implemented**: `Shift` CRUD (`/shifts/*`) stores `start_time`, `end_time`, `grace_period_minutes` (default `15`), and `overtime_threshold_hours` (default `8`). At check-out (`mobile.py`), `total_hours = math.floor((check_out_time - check_in_time).total_seconds() / 3600)` and `overtime_hours = max(0, total_hours - (worker.daily_working_hours or 0))` (where `Worker.daily_working_hours` defaults to `9.0`).
- **Not Wired / Gaps**:
  - `backend/app/services/shift_services.py` (`is_late()`, `calculate_overtime()`) is **never imported or called**.
  - `AttendanceRecord.is_late` is **never populated** at check-in (remains `None`), and `Shift.grace_period_minutes` / `Shift.overtime_threshold_hours` are **not used** in attendance calculation.
  - **Overnight shifts**: Check-out queries `AttendanceRecord.date == local_time.date()`. Cross-midnight check-outs fail with `400 "No check-in found"`.
  - **Missing check-outs**: Records remain `status="checked_in"` (`check_out_time=None`, `total_hours=None`, `overtime_hours=0`); no auto-checkout job exists.

### 10.2 Timezone Handling
DB `DateTime` columns store UTC-naive timestamps (`datetime.utcnow()`, or converted from `device_time_utc` in offline sync). `AttendanceRecord.date` is derived in `pytz.timezone(site.timezone)`, and API responses convert UTC-naive datetimes to site-local time via `ORMBase.to_local_time(timezone_str)`.

### 10.3 Payroll (Internal Ledger Only)
`GET /workers/{worker_id}/payroll` filters `status == "checked_out"` records for the requested `year`/`month`:
- `contract` workers: `gross = round(math.floor(total_hours or 0) * (worker.hourly_rate or 0), 2)` (`ot_multiplier` is not applied).
- `permanent` workers: `gross = round(present_days * (worker.daily_rate or 0), 2)`.
- `net_payable = round(gross + total_bonuses - total_advances - total_deductions, 2)` from `PayrollEntry` (`advance | deduction | bonus | payment`). **No external payroll integration exists.**

## Chapter 11: Database Schema and Migrations

> **Note**: None of `backend/app/models/*.py` define SQLAlchemy `relationship()` attributes or `__table_args__`.

| Table | PK | Key Columns, Types & Constraints |
|---|---|---|
| **`users`** | `id` (`UUID`) | `username` (unique, NOT NULL), `email` (unique), `employee_name`, `password_hash` (NOT NULL), `encrypted_password`, `role` (NOT NULL), `site_id` (`UUID`), `status` (`"active"`) |
| **`projects`** | `id` (`UUID`) | `name` (NOT NULL), `code` (unique, nullable), `description`, `client_name`, `status` (`"active"`), `start_date`, `end_date`, `updated_at`, `is_deleted` (NOT NULL, `false`), `deleted_at`, `deleted_by` |
| **`sites`** | `id` (`UUID`) | `project_id` (FK `projects.id`, NOT NULL), `name` (NOT NULL), `address`, `latitude`/`longitude` (NOT NULL), `geofence_radius` (`200`), `timezone` (`"Asia/Riyadh"`), `boundary_type` (NOT NULL, `"circle"`), `polygon_coords` (`JSON`), `status`, `created_at`, `updated_at`, `is_deleted` (NOT NULL, `false`), `deleted_at`, `deleted_by` |
| **`shifts`** | `id` (`UUID`) | `project_id` (FK `projects.id`), `name` (NOT NULL), `start_time`/`end_time` (NOT NULL), `grace_period_minutes` (`15`), `overtime_threshold_hours` (`8`) |
| **`workers`** | `id` (`String`) | `full_name` (NOT NULL), `mobile` (unique, NOT NULL), `id_number` (unique, NOT NULL), `joining_date`, `photo_url`, `id_url`, `face_embedding` (`ARRAY(Float)`), `project_id` (FK `projects.id`), `site_id` (FK `sites.id`), `shift_id` (FK `shifts.id`), `role`, `type`, `status`, rates, `daily_working_hours` (`9.0`), `ot_multiplier` (`1`), `updated_at`, `is_deleted` (NOT NULL, `false`), `deleted_at`, `deleted_by` |
| **`attendance_records`** | `id` (`UUID`) | `worker_id` (FK `workers.id`, NOT NULL), `check_in_site_id` (FK `sites.id`, NOT NULL), `check_out_site_id` (FK `sites.id`), `project_id` (FK `projects.id`, NOT NULL), `date` (`Date`, NOT NULL), `check_in_time`/`check_out_time`, `check_in_lat/lng`, `check_out_lat/lng`, `check_in_selfie_url`/`check_out_selfie_url`, `device_attendance_id` (unique), `check_out_device_attendance_id` (unique), `status`, `is_late`, `geofence_valid`, `total_hours`, `overtime_hours` |
| **`payroll_entries`** | `id` (`UUID`) | `worker_id` (FK `workers.id`, NOT NULL), `year`, `month`, `entry_type` (`"advance"`), `amount` (NOT NULL), `date` (NOT NULL), `note`, `created_at`, `created_by` |
| **`audit_logs`** | `id` (`UUID`) | `action` (NOT NULL), `entity_type` (NOT NULL), `entity_id`, `details`, `performed_by` (`UUID`), `performed_by_name`, `performed_by_role`, `created_at` |
| **`face_logs`** | `id` (`UUID`) | `created_at` (NOT NULL), `event_type` (NOT NULL), `worker_id`, `worker_name`, `site_id`, `site_name`, `similarity_score`, `threshold`, `result` (NOT NULL), `embedding_length`, `selfie_object_key`, `device_attendance_id` (unique), `notes` |
| **`geofence_logs`** | `id` (`UUID`) | `created_at` (NOT NULL), `event_type` (NOT NULL), `worker_id`, `worker_name`, `site_id`, `site_name`, `boundary_type`, `site_lat/lng`, `worker_lat/lng`, `distance_m`, `radius_m`, `polygon_points`, `result` (NOT NULL), `device_attendance_id` (unique), `notes` |
| **`reportlog`** | `id` (`UUID`) | Defined in `app/models/report_log.py` (`report_type`, `generated_by`, `generated_at`, `filters` JSON); not imported in `app/models/__init__.py` |

### 11.1 Alembic Migration Chain (25 Linear Revisions)
`backend/alembic/env.py` escapes `%` in `DATABASE_URL` (`replace("%", "%%")`) for `ConfigParser` and reads `DB_SSLMODE` (default `"require"`, `"disable"` inside Docker).

| Revs | Range | Key Schema Changes |
|---|---|---|
| 1 | `13e376652934` | Initial tables (`audit_logs`, `projects`, `users`, `shifts`, `sites`, `workers`, `attendance_records`) |
| 2–6 | `4f13cf40fda1` -> `e655ace74920` | Split `site_id` into `check_in_site_id` + nullable `check_out_site_id`; add `is_deleted`/`deleted_at`/`deleted_by` |
| 7–13 | `3991115ac1da` -> `6eeae43bcfde` | Nullable `projects.code`, unique `workers.mobile`, `users.employee_name`, site polygon columns, unique `users.email`, `users.plain_password` |
| 14–22 | `9d58f43288a6` -> `2867a9506cf8` | `face_logs`, `geofence_logs`, `payroll_entries`, audit actor cols, worker OT/hours, `sites.timezone`, `updated_at`, `selfie_object_key`, `device_attendance_id` |
| 23–25 | `a1b2c3d4e5f6` -> `c3d4e5f6a7b8` (head) | Add & backfill `users.encrypted_password`, drop `users.plain_password`, add unique `check_out_device_attendance_id` & log `device_attendance_id` |

## Chapter 12: Storage, Uploads and Reports

- **Upload Validation (`upload_validation.py`)**: Enforces `MAX_UPLOAD_BYTES` (default `10 MB`, hard cap `25 MB`), `4096x4096` / `16_000_000` pixel limits, `DecompressionBombWarning` rejection, `img.verify()` + `decoded.load()`, strict `JPEG`/`PNG`/`WEBP` MIME-to-format match, and UUID filenames.
- **R2 Storage (`r2.py`, `image_service.py`, `image_service_failed.py`)**: Resizes attendance images to `(640, 640)` JPEG (`quality=60`), uploads via `boto3` S3v4, generates `300`-second presigned URLs, and deletes newly uploaded R2 objects if the DB commit fails.
- **Reports (`report_service.py`)**: Generates `.xlsx` (`openpyxl`/`pandas`) and `.pdf` (`reportlab`) reports via `POST /reports/generate`.

---

# PART IV — Frontend (`admin-dashboard/`)

## Chapter 13: React Architecture, Authentication and Routing

- **Entry & Providers (`src/app/main.jsx`, `App.jsx`)**: `React.StrictMode` -> `QueryClientProvider` (default React Query settings) -> `AuthProvider` -> `ThemeProvider` -> `BrowserRouter` + `Toaster`.
- **Auth (`AuthContext.jsx`, `ProtectedRoute.jsx`)**: Reads `access_token` from `localStorage`, decodes via `jwtDecode`, checks `decoded.exp * 1000 < Date.now()`, redirects unauthenticated users to `/login`, and enforces `roles={["admin"]}` on `/users`, `/audit-logs`, `/administration`, `/data-management`, `/media-repository`, and `/diagnostics/*`.
- **Axios (`src/core/api/axios.js`)**: `baseURL = import.meta.env.VITE_API_BASE_URL`, attaches Bearer token, and on HTTP `401` clears `access_token` and redirects to `/login`.
- **Libraries**: Tailwind CSS + `lucide-react` + `Recharts` + `@vis.gl/react-google-maps` + dynamic `xlsx` import (`BulkImportModal.jsx`). (`@mui/material`, `react-leaflet`, and `papaparse` remain in `package.json` but are unused in `src/`.)

## Chapter 14: Page-to-API Mapping & Dashboard Refresh Behavior

| Module (`src/modules/...`) | Pages / Key Components | Route(s) | Backend API Endpoints Called |
|---|---|---|---|
| `auth` | `LoginPage.jsx`, `ForgotPasswordPage.jsx` | `/login`, `/forgot-password` | `POST /auth/login`, `/auth/forgot-password`, `/auth/verify-otp`, `/auth/reset-password` |
| `dashboard` | `Dashboard.jsx`, `TodayStatus.jsx`, `WeeklyChart.jsx` | `/` | `GET /dashboard/stats`, `/dashboard/weekly-attendance`, `/dashboard/recent-activity` |
| `projects` | `ProjectsPage.jsx`, `ProjectProfilePage.jsx` | `/projects`, `/projects/:id` | `GET/POST /projects/`, `PUT/DELETE /projects/{id}`, `GET /projects/{id}/summary`, `PUT /projects/{id}/status`, `PATCH /projects/{id}/archive` |
| `sites` | `SitesPage.jsx`, `SiteProfilePage.jsx`, `MapPickerModal.jsx` | `/sites`, `/sites/:id` | `GET/POST /sites/`, `GET/PATCH/DELETE /sites/{id}`, `PATCH /sites/{id}/archive`, `GET /projects/`, `GET /workers/`, `GET /attendance`, `GET /timezone/{detect,list}`, `GET /geocode/{reverse,autocomplete,place}` |
| `workers` | `WorkersPage.jsx`, `WorkerProfilePage.jsx`, `BulkImportModal.jsx` | `/workers`, `/workers/:id` | `GET/POST /workers/`, `GET/PATCH/DELETE /workers/{id}`, `PATCH /workers/{id}/archive`, `GET /workers/{id}/photo`, `GET/POST/DELETE /workers/{id}/assets`, `GET /workers/{id}/attendance-{summary,insight}`, `GET /workers/{id}/payroll`, `POST/DELETE /workers/{id}/payroll/entries*`, `GET /workers/template-excel`, `POST /workers/bulk-{validate,create}`, `GET /sites/by-project/{id}` |
| `shifts` | `ShiftsPage.jsx`, `ShiftFormDialog.jsx` | `/shifts` | `GET/POST /shifts/`, `PUT/DELETE /shifts/{id}`, `GET /projects/` |
| `attendance` | `AttendancePage.jsx` | `/attendance` | `GET /attendance/`, `GET /{sites,workers,projects}/` (`checkIn`/`checkOut` in `services.js`/`hooks.js` are dead/unused) |
| `reports` | `ReportsPage.jsx`, `FilterPanel.jsx` | `/reports` | `POST /reports/generate` (`blob`), `GET /{projects,sites,workers}/` |
| `administration` | `AdministrationPage.jsx` | `/administration` (admin) | Navigation hub only |
| `users` | `UsersPage.jsx`, `UserFormDialog.jsx` | `/users` (admin) | `GET/POST /users`, `PATCH/DELETE /users/{id}`, `GET /users/{id}/password` (`AbortSignal`), `GET /workers/` |
| `audit-logs` | `AuditLogsPage.jsx` | `/audit-logs` (admin) | `GET /audit-logs/` |
| `data_management` | `DataManagementPage.jsx`, `ArchiveTable.jsx` | `/data-management` (admin) | `GET /{entity}?include_deleted=true`, `PATCH /{entity}/{id}/restore`, `DELETE /{entity}/{id}/force-delete` |
| `media_repository` | `MediaRepositoryPage.jsx` | `/media-repository` (admin) | `GET /admin/media`, `DELETE /admin/media`, `GET /workers/` |
| `diagnostics` | `DiagnosticsPage.jsx`, `FaceRecognitionLogsPage.jsx`, `GeofenceLogsPage.jsx`, `SystemHealthPage.jsx`, `ApiErrorLogsPage.jsx` | `/diagnostics/*` (admin) | `GET /diagnostics/face-logs`, `GET /diagnostics/geofence-logs` (`SystemHealthPage.jsx` & `ApiErrorLogsPage.jsx` are `"Coming Soon"` stubs) |

- **Dashboard Refresh Behavior (Not Real-Time)**: `Dashboard.jsx` fetches `stats`, `weekly-attendance`, and `recent-activity` **once on mount** (`useEffect(..., [])`). There are **no** WebSockets, **no** Server-Sent Events, and **no** active polling (`useSystemHealth` defines `refetchInterval: 30000` in `diagnostics/hooks.js`, but `SystemHealthPage.jsx` is a stub and does not invoke it).
- **View Password State Safety (`UsersPage.jsx`)**: Uses `AbortController` + incrementing `requestId` to abort in-flight `GET /users/{id}/password` calls and reset dialog state on close, user switch, or unmount.

---

# PART V — Android `AttendCrew` (`APK/`)

## Chapter 15: Android Architecture, Networking and Local Security

- **Gradle & Manifest (`APK/app/build.gradle.kts`, `AndroidManifest.xml`)**:
  - `applicationId = "com.attendcrew.app"`, `compileSdk = 36`, `minSdk = 23`, `targetSdk = 36`, `versionCode = 9`, `versionName = "1.2.1"`.
  - `BuildConfig.API_BASE_URL`: `"https://app.aintsol.com/api/"` (`release`, `isDebuggable = false`, `isMinifyEnabled = true`, `isShrinkResources = true`); `"http://10.187.30.114:8000/"` (`debug`, permitted via `src/debug/res/xml/network_security_config.xml`). Release `network_security_config.xml` sets `cleartextTrafficPermitted="false"`.
  - Permissions: `INTERNET`, `ACCESS_FINE_LOCATION`, `ACCESS_COARSE_LOCATION`, `CAMERA`, `VIBRATE`; `AD_ID` removed via `tools:node="remove"`.
- **Retrofit & Auth (`RetrofitInstance.kt`, `AuthInterceptor.kt`)**: `90s` call timeout, `30s` connect/read/write timeouts; `HttpLoggingInterceptor` is `Level.BODY` in debuggable builds and `Level.NONE` in release. `AuthInterceptor` injects Bearer JWT and calls `TokenManager.clearAll()` on HTTP `401`.
- **Keystore JWT (`TokenCipher.kt`, `TokenManager.kt`)**: 256-bit `AndroidKeyStore` AES-GCM key (`AES/GCM/NoPadding`, 12-byte IV, 128-bit tag, `"v1:<iv>:<ct>"` in `auth_prefs`). Migrates legacy plaintext `access_token` only after round-trip decrypt verification; fails closed to `null` on missing/invalidated Keystore keys.
- **Backup Exclusions**: `allowBackup="false"`, `fullBackupContent="false"`, and `data_extraction_rules.xml` excludes `auth_prefs.xml`, `db_key_prefs.xml`, and `db_keys.xml` from `<cloud-backup>` and `<device-transfer>`.

## Chapter 16: Room Schema and SQLCipher

- **Database (`AppDatabase.kt`)**: `"attendance_manager.db"`, `version = 8`, `exportSchema = true`, encrypted with **SQLCipher 4.5.4** (`DbKeyManager.kt` stores 32 random bytes in `EncryptedSharedPreferences` `"db_keys"` and derives a 32-byte SHA-256 passphrase). `MIGRATION_7_8` adds `httpStatus` and `lastAttemptAt` to `attendance_outbox`.
- **8 Entities**: `workers` (`WorkerEntity`, `reconcileActiveWorkers` chunks IDs in batches of 500), `attendance` (`AttendanceEntity`), `attendance_outbox` (`AttendanceOutboxEntity`), `site_geofence` (`SiteGeofenceEntity`), `site_workers` (`SiteWorkerEntity`), `dashboard_stats` (`DashboardStatsEntity`), `dashboard_weekly` (`WeeklyDayEntity`), `dashboard_recent_activity` (`RecentActivityEntity`).
- **Logout Behavior**: `TokenManager.clearAll()` clears `auth_prefs` only; Room database (`attendance_manager.db`) is **not** wiped on logout.

## Chapter 17: Face Recognition Pipeline and Thresholds

```tikz
\begin{tikzpicture}[
  node distance=5mm,
  stage/.style={draw=accent!70!black, fill=codebg, rounded corners=2pt, minimum width=9.5cm, minimum height=0.68cm, align=center, font=\footnotesize},
  arr/.style={-{Stealth[length=2mm]}, thick, draw=accent!70!black}
]
  \node[stage] (cam) {1. CameraX + FaceAnalyzer (live gate: NO\_FACE / MULTIPLE\_FACES / oval / blink in strictMode)};
  \node[stage, below=of cam] (blur) {2. CameraScreen.kt: Laplacian blur score >= 80.0 + same-day duplicate check};
  \node[stage, below=of blur] (mlkit) {3. FaceDetectorHelper.detectSingleFace(): rejects 0 or >1 faces BEFORE embedding};
  \node[stage, below=of mlkit] (tflite) {4. FaceEmbeddingManager: 112x112 crop -> (RGB - 127.5)/128 -> MobileFaceNet -> L2 Float[192]};
  \node[stage, below=of tflite] (match) {5. FaceMatcher.evaluateTargetMatch(): 1:N vs all active enrolled workers (0.78f / 0.06f / 0.82f)};
  \node[stage, below=of match] (out) {6. GeoFenceLocalChecker -> Enqueue Outbox (localVerified=true/false) + WorkScheduler};

  \draw[arr] (cam) -- (blur);
  \draw[arr] (blur) -- (mlkit);
  \draw[arr] (mlkit) -- (tflite);
  \draw[arr] (tflite) -- (match);
  \draw[arr] (match) -- (out);
\end{tikzpicture}
```

- **Thresholds (`FaceMatcher.kt`)**: `DEFAULT_MATCH_THRESHOLD = 0.78f`, `DEFAULT_MIN_MARGIN = 0.06f`, `DEFAULT_SINGLE_CANDIDATE_THRESHOLD = 0.82f`.
- **Rejection `reason` Codes**: `INVALID_PROBE`, `NO_VALID_CANDIDATES`, `TARGET_NOT_ENROLLED`, `OTHER_WORKER_BEST` (selected worker ID is never swapped), `SINGLE_CANDIDATE_BELOW_THRESHOLD`, `BELOW_THRESHOLD`, `INSUFFICIENT_MARGIN`.
- **Debug Mode (`DebugFaceTestScreen.kt`)**: Gated by `BuildConfig.DEBUG`; executes the exact pipeline as a read-only dry run without writing attendance or outbox rows.

## Chapter 18: Offline Outbox, WorkManager and Release Signing

```tikz
\begin{tikzpicture}[
  node distance=8mm and 12mm,
  st/.style={draw=accent!70!black, fill=codebg, rounded corners=2pt, minimum width=2.5cm, minimum height=0.8cm, align=center, font=\footnotesize\bfseries},
  arr/.style={-{Stealth[length=2mm]}, thick, draw=accent!70!black}
]
  \node[st] (new) {new};
  \node[st, right=14mm of new] (inf) {in\_flight};
  \node[st, right=26mm of inf, yshift=16mm] (sync) {synced\\(photo deleted)};
  \node[st, right=26mm of inf] (rej) {rejected\\(photo kept)};
  \node[st, right=26mm of inf, yshift=-17mm] (fail) {failed\\(retryable)};

  \draw[arr] (new) -- node[above, font=\scriptsize] {claim} (inf);
  \draw[arr] (inf) -- node[above, sloped, font=\scriptsize] {2xx + valid ack} (sync);
  \draw[arr] (inf) -- node[above, font=\scriptsize] {403 / 400} (rej);
  \draw[arr] (inf) -- node[above, sloped, font=\scriptsize] {401/408/429/5xx} (fail);
  \draw[arr] (fail.south west) to[bend left=32] node[below, font=\scriptsize] {>5m stale / retry} (inf.south);
\end{tikzpicture}
```

- **Outbox & WorkManager (`OutboxSyncProcessor.kt`, `WorkScheduler.kt`, `AttendanceSyncWorker.kt`)**:
  - Serialized by `SyncCoordinator.mutex`; batch size `20`; `recoverStaleInFlight` resets rows stuck `> 5` minutes.
  - `validateAcknowledgement()` requires `2xx` + `OfflineSyncAckResponse.persisted == true` + matching `deviceAttendanceId` + matching `outcome` (`"attendance_recorded"` vs `"failed_attempt_recorded"`).
  - Photo files are deleted **only** on validated `2xx`; `403`/`400` rows become `"rejected"` and retain photos indefinitely (no TTL).
  - `WorkScheduler` enqueues one-time (`"attendance_sync_now"`) and 15-minute periodic (`"sync_attendance_outbox"`) jobs with `NetworkType.CONNECTED` and `30s` exponential backoff.
- **Release Signing & Play Store (`APK/app/build.gradle.kts`, `proguard-rules.pro`)**:
  - Release `signingConfig` reads `MYAPP_UPLOAD_STORE_FILE`, `MYAPP_UPLOAD_STORE_PASSWORD`, `MYAPP_UPLOAD_KEY_ALIAS`, and `MYAPP_UPLOAD_KEY_PASSWORD` from git-ignored `APK/local.properties`.
  - Build commands: `./APK/gradlew -p APK testDebugUnitTest assembleDebug` (debug) and `./APK/gradlew -p APK bundleRelease` (Play Store `.aab`).

---

# PART VI — Infrastructure, Operations, Security & KSA Privacy

## Chapter 19: Docker, Proxy Architecture, Scripts & Environment Variables

### 19.1 Three Compose Environments (Prepared vs Live)
1. **Local Development** (`docker-compose.yml` + `docker-compose.dev.yml`, project `attendancemanager`): Exposes `5433`, `8000`, `5173`; bind-mounts source; `DB_SSLMODE=disable`.
2. **Local Production-Like (No Caddy)** (`docker-compose.yml` + `docker-compose.prod.yml`, project `attendancemanager-prod`): Exposes `80` on `frontend` (`172.19.0.4`), internal `db` & `backend`, volume `attendancemanager_postgres_data_prod`.
3. **Prepared VPS Production (With Caddy)** (+ `docker-compose.vps.yml`): Resets `frontend` host ports, adds `caddy:2.9-alpine` (`172.19.0.5`, ports `80`/`443`), configures `NGINX_TRUSTED_EDGE_PROXY_CIDRS=172.19.0.5/32` (`geo`/`map` `X-Forwarded-Proto` anti-spoofing), and sets `DB_SSLMODE=disable`. **Note**: No live VPS has been provisioned or deployed yet; public DNS, Let's Encrypt ACME, and UFW rules are prepared and **Not Verified** against a live server.

### 19.2 Deployment & Operational Scripts
- **`deploy/*.sh`** (sourced from `deploy/lib/common.sh`, enforcing branch `main` + clean Git tree + `.env.docker.prod`): `bootstrap-vps.sh`, `pull-source.sh`, `configure.sh`, `deploy.sh`, `update.sh`, `backup.sh` (`pg_dump` custom + `.sha256` + retention `10`), `restore.sh` (`--schema=public`, requires `0` tables + `RESTORE`), `rollback.sh` (re-tags `:rollback-prev` via `.deploy-state/release-previous.json`; checks Alembic rev unless `FORCE_SCHEMA_COMPAT=true`), `status.sh`, `doctor.sh`, `logs.sh`, `restart.sh`, `stop.sh`.
- **`docker/scripts/prod-*.sh`**: Local non-Caddy equivalents without Git/branch checks or `.deploy-state`.

### 19.3 Environment Variables Reference

| Variable | Req / Default | Used By & Purpose |
|---|---|---|
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Required | `db` container, `backup.sh`, `restore.sh`; `common.sh` checks password matches `DATABASE_URL` |
| `DATABASE_URL` | Required | SQLAlchemy & Alembic (must target `db:5432` in prod) |
| `SECRET_KEY`, `PASSWORD_ENCRYPTION_KEY` | Required | JWT signing (`>=32` chars, non-default) & Fernet key (32-byte urlsafe base64) |
| `SQL_ECHO`, `DB_SSLMODE` | `false`, `require` (`disable` in Docker) | SQL logging & Postgres SSL mode |
| `ENVIRONMENT`, `APP_ENV`, `ENABLE_DOCS` | `production` in prod/VPS | `production`/`prod` disables `/docs`, `/redoc`, `/openapi.json` |
| `APP_DOMAIN`, `ACME_EMAIL`, `CORS_ORIGINS` | Required (VPS) / comma-separated | Caddy TLS & FastAPI CORS allowlist |
| `TRUSTED_PROXY_CIDRS`, `FORWARDED_ALLOW_IPS`, `NGINX_TRUSTED_EDGE_PROXY_CIDRS` | `172.19.0.4/32`, `172.19.0.4`, `172.19.0.5/32` | Strict proxy trust chain (Caddy -> Nginx -> Uvicorn) |
| `THRESHOLD`, `OFFLINE_MAX_FUTURE_SKEW_SECONDS`, `OFFLINE_MAX_AGE_DAYS` | `0.75`, `300`, `30` | Backend face threshold & offline timestamp bounds |
| `MAX_UPLOAD_BYTES` / `MAX_UPLOAD_SIZE_MB`, `MAX_IMAGE_*` | `10 MB` (cap `25 MB`), `4096x4096`, `16 MP` | `upload_validation.py` image bounds |
| `RATE_LIMIT_ENABLED`, `RATE_LIMIT_<SCOPE>_*` | `true`, per-endpoint defaults | `rate_limiter.py` (`AUTH_*`, `MOBILE_OFFLINE_SYNC`, `GEOCODE`) |
| `R2_*`, `MAILGUN_*`, `GOOGLE_MAPS_API_KEY`, `VITE_*` | Optional (`""`) | R2 storage, Mailgun OTP, Google Maps, frontend `VITE_API_BASE_URL` |
| `BACKUP_RETENTION_COUNT`, `SKIP_*`, `FORCE_SCHEMA_COMPAT` | `10`, `false`, `false` | `deploy/*.sh` operational flags |

## Chapter 20: Production Operations, Recovery and Security Handover

### 20.1 Secrets and Credentials Management

| Secret / Credential | Purpose & Config Location | Custody, Migration & Rotation Impact |
|---|---|---|
| `SECRET_KEY` | Signs `HS256` JWTs (`.env.docker.prod`, `backend/.env`) | Rotating invalidates all active Web & Android JWTs immediately (users must re-login) |
| `PASSWORD_ENCRYPTION_KEY` | Fernet key for `users.encrypted_password` | **Must be preserved during DB migration**; losing it makes stored `site_incharge` passwords undecryptable |
| `POSTGRES_PASSWORD` & `DATABASE_URL` | DB auth (`.env.docker.prod`) | Password in `DATABASE_URL` must be URL-encoded (`common.sh` validates match) |
| `R2_ACCESS_KEY` / `R2_SECRET_KEY` | Cloudflare R2 S3v4 access | Rotate in Cloudflare dashboard & `.env.docker.prod`, then restart `backend` |
| `MAILGUN_API_KEY` | Admin OTP emails | Rotate in Mailgun & `.env.docker.prod`, then restart `backend` |
| `GOOGLE_MAPS_API_KEY` / `VITE_GOOGLE_MAPS_API_KEY` | Server `/geocode/*` & browser map | Restrict by IP/HTTP referrer; changing `VITE_*` requires rebuilding `frontend` image |
| Android Upload Keystore | Signs Play Store `.aab` (`APK/local.properties`) | **Irreplaceable** without Play App Signing key reset; store offline in encrypted vault |

### 20.2 Database Backup, Recovery and RPO/RTO
- `deploy/backup.sh` creates custom-format `.dump` files, validates TOC with `pg_restore --list`, writes `.sha256` sidecars, and keeps `BACKUP_RETENTION_COUNT=10` local backups. **Off-server replication** (encrypted copy to object storage or secondary host) must be added externally.
- `deploy/restore.sh` verifies `.sha256`, requires `0` public tables and `RESTORE` confirmation, and runs `pg_restore --schema=public --no-owner --no-acl --exit-on-error`. Restoring an older schema against newer code requires matching `alembic upgrade head` or `rollback.sh`.
- **Formal RPO/RTO**: **Not Yet Formally Established**; define contractual RPO/RTO targets before production go-live.

### 20.3 Cloudflare R2 Storage Recovery
- R2 stores worker photos, worker assets, and compressed attendance/failed-attempt selfies (`300s` presigned URLs).
- **Critical Distinction**: `pg_dump` does **not** back up Cloudflare R2 objects. R2 bucket versioning, lifecycle rules, and cross-bucket replication must be configured in Cloudflare directly (**Not Verified** in repo).
- Failed DB commits clean up newly uploaded R2 objects (`mobile.py`); however, `force-delete` on workers/sites/projects removes DB rows **without** deleting R2 objects (creating potential orphan objects).

### 20.4 Monitoring and Incident Response
- **Existing Mechanisms**: Docker healthchecks (`db`, `backend`, `frontend`, `caddy`), `deploy/status.sh`, `deploy/doctor.sh`, `deploy/logs.sh`, and `/diagnostics/{face,geofence}-logs`. No external APM/Prometheus/alerting service is configured.
- **Incident Playbooks**:
  - *Backend/DB unavailable*: Run `./deploy/status.sh` and `./deploy/logs.sh backend db`; verify `db` health and disk space (`df -h`).
  - *Disk exhaustion*: Prune old local backups beyond off-server copies; never run `docker volume rm` on `postgres_data_prod`.
  - *R2 / Mailgun failures*: Check `./deploy/logs.sh backend` for `boto3` or Mailgun HTTP errors and verify keys in `.env.docker.prod`.
  - *Android sync backlog*: Check `401`/`403`/`5xx` in backend logs and `/diagnostics/face-logs`; stale `in_flight` rows recover after 5 min.
  - *Database migration failure*: Restore pre-update `.dump` created by `update.sh` via `restore.sh` or inspect `alembic current`.
  - *Suspected credential compromise / data breach*: Rotate `SECRET_KEY` (forces global logout), rotate compromised R2/Mailgun/DB keys, preserve `audit_logs` & container logs, and escalate for KSA PDPL breach notification assessment.

### 20.5 Data Retention and Deletion Behavior

| Data Category | Soft Delete (`archive`) | Hard Delete (`force-delete` / `DELETE`) | Automated Retention / TTL |
|---|---|---|---|
| Projects, Sites, Workers | `is_deleted=True`, `status="inactive"` | Deletes DB rows (does **not** delete R2 objects) | **Not Implemented** |
| Users (`site_incharge`) | None | `DELETE /users/{id}` permanent (`admin` blocked) | **Not Implemented** |
| Attendance, Face/Geofence Logs | None | Deleted on project/site/worker `force-delete` | **Not Implemented** |
| R2 Photos & Worker Assets | Retained | Manual via `DELETE /admin/media` or `/workers/{id}/assets` | **Not Implemented** |
| Android Room DB & Rejected Photos | Retained on logout | Not auto-deleted (`OutboxDao.clearAll` unused) | **Not Implemented** |

## Chapter 21: Data Protection, Privacy and KSA Regulatory Considerations

- **Personal & Sensitive Data Processed**: Worker names, mobile numbers, ID numbers, employment/salary rates, attendance timestamps, GPS coordinates/site history, enrollment & attendance photos, 192-dim MobileFaceNet face embeddings (**biometric-related data**), credentials/JWTs, and audit/diagnostic logs.
- **Verified Technical Controls**: TLS 1.2/1.3 via Caddy, SQLCipher DB encryption, AndroidKeyStore AES-256-GCM JWT storage, `allowBackup="false"` + `data_extraction_rules.xml`, bcrypt + `"pv"` token revocation, Fernet encryption for `site_incharge` passwords, upload validation, and site-scoped photo access control.
- **KSA PDPL Mapping (Legal Review Required — Not Legal Advice or Certification)**:
  - *Special Categories (Biometric & Location)*: Face embeddings, enrollment/attendance photos, and GPS tracking require explicit lawful basis, necessity/proportionality assessment, and privacy notice review under Saudi PDPL and implementing regulations.
  - *Unresolved Organizational Obligations*: Formal privacy notice in Arabic/English, worker consent/employment-necessity documentation, retention/destruction schedules, Data Subject Request (DSR) workflows (access, correction, deletion), cross-border transfer assessment (Cloudflare R2, Mailgun, Google Maps), Data Processing Agreements (DPAs), and 72-hour PDPL/SDAIA breach-response procedures.

---

# PART VII — Testing, Acceptance and Handover

## Chapter 22: Test Coverage and Physical-Device Acceptance Criteria

| Test Layer | Command / Scope | Current Status |
|---|---|---|
| **Backend Unit Tests** | `backend/venv/bin/python -m unittest discover -s backend/tests -q` | **Executed** (`82` tests passing) |
| **Android JVM Unit Tests** | `./APK/gradlew -p APK testDebugUnitTest` | **Executed** (`40` tests across 5 test classes) |
| **Frontend Production Build** | `cd admin-dashboard && npm run build` | **Executed** (Vite bundle succeeds) |
| **Docker Compose Validation** | `docker compose ... config -q` (dev, prod, vps) | **Executed** (validates cleanly) |
| **Isolated Deployment E2E** | Local `am-vps-e2e` / `am-git-e2e` tests | **Executed** in prior phase |
| **Physical-Device & UAT** | Real Android hardware, live VPS TLS/DNS, end-user UAT | **Not Verified** (pending execution) |

### 22.1 Android Physical-Device Acceptance Checklist (Pending)
- [ ] Fresh install, login, Keystore JWT encryption, app restart, and device reboot persistence.
- [ ] Legacy plaintext `access_token` upgrade migration (if applicable) without logout.
- [ ] Worker sync, worker deactivation/reactivation reconciliation, and face enrollment.
- [ ] 1:N wrong-person rejection (`OTHER_WORKER_BEST`) and multi-face rejection before embedding.
- [ ] Geofence inside/outside boundary check (circle and polygon).
- [ ] Online check-in/out and offline check-in/out -> reconnect -> WorkManager sync -> photo deletion on `2xx` ack.
- [ ] Duplicate `deviceAttendanceId` idempotency, `403` rejection retaining photo, and app kill mid-sync recovery (`> 5` min).
- [ ] Room `MIGRATION_7_8` upgrade and `allowBackup="false"` / `data_extraction_rules.xml` verification.

## Chapter 23: Troubleshooting, Deliverables & Handover Checklist

### 23.1 Troubleshooting Quick Reference
- **Sudden 401 on valid-looking JWT**: Password reset/update changed `"pv"`, or user was deactivated/deleted. Re-login issues a new token.
- **Mobile 403 on offline check-in or select-site**: Worker is inactive/deleted, or `site_incharge` has an explicit `users.site_id` mismatch. Outbox marks row `"rejected"` and keeps the photo.
- **Outbox stuck in `in_flight`**: `OutboxSyncProcessor.processAll()` automatically resets rows older than `5` minutes to `"failed"`.
- **Face rejected (`OTHER_WORKER_BEST` / `INSUFFICIENT_MARGIN`)**: Inspect `/diagnostics/face-logs` or test in debug builds via `DebugFaceTestScreen`.
- **`alembic current` ValueError or SSL error**: Ensure `backend/alembic/env.py` escapes `%` in `DATABASE_URL` and `DB_SSLMODE=disable` in Docker.
- **`rollback.sh` Alembic mismatch**: A migration ran in the newer release; downgrade carefully or pass `FORCE_SCHEMA_COMPAT=true` if backward-compatible.

### 23.2 SOW Documentation Deliverables Status
- **Existing**: Technical Handover Handbook v2.1 (`docs/ATTENDANCE_MANAGER_TECHNICAL_HANDBOOK.md` & `.pdf`), VPS Deployment Runbook (`docs/VPS_DEPLOYMENT_RUNBOOK.md`), Repository `Readme.md`.
- **Remaining to Create**: Admin User Guide, Site Supervisor (`AttendCrew`) User Guide, and Formal UAT & Training Sign-Off Package (no training has occurred yet).

### 23.3 Engineering Handover Checklist
1. Transfer GitHub ownership/access for `WasimKaunain/AttendanceManager` and `WasimKaunain/AttendCrew`.
2. Transfer `PASSWORD_ENCRYPTION_KEY` and `SECRET_KEY` securely if migrating an existing DB.
3. Transfer Cloudflare R2, Mailgun, Google Maps API keys, and Android Play Store upload keystore + `local.properties`.
4. Provision VPS per [VPS_DEPLOYMENT_RUNBOOK.md](file:///home/wasim-konain/Desktop/Desktop/Attendance%20Manager/docs/VPS_DEPLOYMENT_RUNBOOK.md), configure off-server DB backups & R2 versioning, and execute the physical-device acceptance checklist.
