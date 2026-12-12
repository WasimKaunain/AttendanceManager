# Attendance Manager

Attendance Manager is a construction workforce attendance and project management platform. It enables administrators and roaming site supervisors to manage projects, sites, geofences, workers, face-recognition attendance, payroll, and reports across a web admin dashboard and a native Android application (`AttendCrew`).

## Features

- Multi-project and multi-site management with circle/polygon geofencing
- Worker onboarding, asset management, and bulk Excel validation/import
- On-device face recognition (MobileFaceNet TFLite) and offline-first synchronization
- Real-time attendance tracking, payroll calculations, and PDF/Excel reporting
- Role-based access control (`admin`, `site_incharge`) and audit logging

## Repository Structure

```text
AttendanceManager/
├── backend/            # FastAPI, SQLAlchemy, Alembic, PostgreSQL API
├── admin-dashboard/    # React 19, Vite 7, Tailwind CSS admin portal
├── APK/                # Independent Git repository (WasimKaunain/AttendCrew)
├── deploy/             # VPS bootstrap, Caddy HTTPS, deploy/update/backup/rollback scripts
├── docker/scripts/     # Local production Docker helper scripts
├── docs/               # Project documentation (privacy policy, etc.)
├── docker-compose.yml
├── docker-compose.dev.yml
├── docker-compose.prod.yml
└── docker-compose.vps.yml
```

## Technology Stack

- **Admin Dashboard**: React 19, Vite 7, Tailwind CSS, Nginx
- **Backend API**: Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16
- **Mobile App (`APK/`)**: Kotlin, Jetpack Compose, CameraX, ML Kit, TensorFlow Lite (MobileFaceNet), Room + SQLCipher
- **Infrastructure & Storage**: Docker Compose, Caddy (HTTPS/Let's Encrypt), Cloudflare R2, Mailgun

## Documentation

- [VPS Deployment Runbook](docs/VPS_DEPLOYMENT_RUNBOOK.md)
- [Technical Handover Handbook (Markdown)](docs/ATTENDANCE_MANAGER_TECHNICAL_HANDBOOK.md)
- [Technical Handover Handbook (PDF)](docs/ATTENDANCE_MANAGER_TECHNICAL_HANDBOOK.pdf)
- [Docker Local & Development Setup](DOCKER_SETUP.md)
- [VPS Production Deployment Guide](DEPLOYMENT_GUIDE.md)
- [Privacy Policy](docs/privacy-policy.md)

## License

Private project. All rights reserved.
