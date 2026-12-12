
# Attendance Manager — Project Instructions

## 1. Project Overview

Attendance Manager is a construction workforce attendance management system.

It consists of three major components:

1. Backend API — Python, FastAPI and SQLAlchemy.
2. Admin Dashboard — React, Vite and Tailwind CSS.
3. Android Application — Kotlin-based Android application named AttendCrew.

The system allows administrators and site managers to manage construction projects, sites, workers and their attendance using face recognition.

Understand the existing implementation before proposing or making changes.

Do not assume that the documented architecture is always identical to the current code. Inspect the source code and configuration files first.

## 2. Repository Structure

The workspace contains TWO INDEPENDENT Git repositories.

### Repository A: AttendanceManager

Root directory: this workspace.

Git remote:
git@github.com:WasimKaunain/AttendanceManager.git

Contains:
- backend/
- admin-dashboard/
- Assets/
- docs/
- Restore/
- Readme.md
- AGENTS.md

### Repository B: AttendCrew

Directory:
APK/

Git remote:
git@github.com:WasimKaunain/AttendCrew.git

This is a separate Git repository nested inside AttendanceManager.

IMPORTANT:
- APK/ has its own .git directory.
- Never assume APK belongs to the parent Git repository.
- Run Android Git commands inside APK/.
- Run backend and dashboard Git commands from the workspace root.
- Never mix commits between these repositories.
- When a task affects both repositories, inspect and manage each repository independently.

## 3. Git Safety Rules

Current development branch in BOTH repositories:

feature/antigravity-development

The main branch is the stable branch.

MANDATORY RULES:

1. Never switch to main unless explicitly instructed by the user.
2. Never commit directly to main.
3. Never merge into main without explicit user approval.
4. Never push code without explicit user approval.
5. Never force push.
6. Never reset, clean, rebase, or discard user changes without permission.
7. Never delete branches without permission.
8. Before modifying files, inspect Git status in every affected repository.
9. Preserve existing uncommitted user changes.
10. Before completing a task, summarize changed files and relevant test results.

Use these commands to inspect repository status:

Parent repository:
git status
git branch --show-current

Android repository:
git -C APK status
git -C APK branch --show-current

If the current branch is not feature/antigravity-development, stop and inform the user before making changes.

## 4. Backend Development

Technology:
- Python
- FastAPI
- SQLAlchemy
- Alembic
- PostgreSQL

Guidelines:
- Follow existing project architecture and coding conventions.
- Reuse existing models, schemas, services and dependencies.
- Avoid duplicating business logic.
- Use proper Pydantic validation.
- Handle exceptions and database transactions correctly.
- Avoid unnecessary database queries.
- Optimize APIs for performance without changing their expected behavior.
- Use pagination for potentially large datasets.
- Maintain backward compatibility unless the task explicitly requires breaking changes.
- Do not modify database schemas without explaining the migration impact.

Database:
- Inspect the current database configuration before making assumptions.
- Never hardcode database credentials.
- Never expose DATABASE_URL or other secrets.
- Never run destructive migrations against production.

## 5. Admin Dashboard Development

Technology:
- React
- Vite
- Tailwind CSS

Guidelines:
- Follow the existing component structure.
- Reuse existing components and hooks.
- Keep API calls consistent with existing service patterns.
- Maintain responsive layouts.
- Handle loading, error and empty states.
- Avoid unnecessary re-renders.
- Do not introduce additional libraries without explaining why.
- Preserve existing UI behavior unless the user requests a change.

## 6. Android Application Development

Technology:
- Kotlin
- Android SDK
- TensorFlow Lite / MobileFaceNet

Guidelines:
- Follow existing Android architecture and conventions.
- Inspect Gradle configuration before changing dependencies.
- Preserve existing face detection and recognition behavior.
- Consider device performance and memory usage.
- Handle camera permissions and lifecycle correctly.
- Maintain compatibility with the existing backend API.
- Do not change application ID, signing configuration or release settings without approval.
- Never expose signing keys or credentials.

## 7. Face Recognition

Face recognition is a core feature.

Before modifying it:
- Understand the existing enrollment and attendance flow.
- Inspect the existing MobileFaceNet TensorFlow Lite integration.
- Preserve existing embedding generation and comparison behavior unless explicitly requested.
- Consider accuracy, lighting conditions and device performance.
- Do not replace the recognition implementation without explaining the trade-offs.

## 8. Storage and Infrastructure

The project has used:
- Vercel for frontend hosting.
- Render for backend hosting.
- PostgreSQL through managed database providers.
- Cloudflare R2 for image and file storage.

These are historical deployment details. Inspect current configuration before assuming any provider or deployment setup is still active.

IMPORTANT:
- Never modify production infrastructure without permission.
- Never expose API keys, database credentials or environment variables.
- Never commit .env files, private keys, keystores or local configuration.
- Never upload sensitive worker information to external services without authorization.

## 9. Restore Directory

Restore/ contains local restoration and deployment scripts from the previous Hostinger deployment.

It is intentionally excluded from Git.

Rules:
- Do not add Restore/ to Git.
- Do not delete or modify its contents without permission.
- Do not use it as the source of truth for the current deployment without inspecting it first.

## 10. Development Workflow

For every task:

1. Understand the requested change.
2. Inspect relevant source files.
3. Check Git status in affected repositories.
4. Explain the implementation approach for substantial changes.
5. Make focused changes.
6. Avoid unrelated refactoring.
7. Run relevant tests, linting or builds.
8. Review the final diff.
9. Report modified files, tests, limitations and any manual steps.

Do not claim something is tested unless the relevant command was actually executed successfully.

## 11. Communication

- Explain technical decisions clearly.
- Prefer maintainable solutions over quick hacks.
- Highlight security, performance and compatibility implications.
- Ask before making destructive or irreversible changes.
- If project requirements are unclear, inspect existing implementation and ask the user when necessary.
- Do not invent APIs, database fields, configuration values or deployment details.

