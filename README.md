# FreelanceBase 🚀

> A modern freelance marketplace connecting clients with skilled freelancers — secure job postings, real-time chat, reporting, and seamless project management.

[![Next.js](https://img.shields.io/badge/Next.js-16-black)](https://nextjs.org/) [![React](https://img.shields.io/badge/React-19-61dafb)](https://react.dev/) [![TypeScript](https://img.shields.io/badge/TypeScript-strict-blue)](https://www.typescriptlang.org/) [![FastAPI](https://img.shields.io/badge/FastAPI-Python-009688)](https://fastapi.tiangolo.com/) [![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0_Async-red)](https://www.sqlalchemy.org/) [![TailwindCSS](https://img.shields.io/badge/TailwindCSS-4-38bdf8)](https://tailwindcss.com/) [![Bun](https://img.shields.io/badge/Bun-1.0+-000000)](https://bun.sh/)

A full-stack platform for clients and freelancers to find, manage, and deliver projects with confidence.

## Table of Contents

- [About](#about)
- [Features](#-features)
- [Tech Stack](#%EF%B8%8F-technology-stack)
- [Project Structure](#-project-structure)
- [Quick Start](#-quick-start)
- [Scripts](#scripts)
- [Architecture Notes](#architecture-notes)
- [Code Quality](#code-quality)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [Security](#security)
- [License](#license)

## About

FreelanceBase is a modern freelance marketplace designed to connect clients with freelancers worldwide. The repository is split into a Next.js frontend (`main-frontend/`) and a FastAPI backend (`roll-backend/`).

## ✨ Features

- Secure authentication with role-based access control (Client / Freelancer) via JWT (HTTP-only cookie) auth.
- Job management: post jobs, apply, manage proposals, track progress to completion.
- Real-time communication: native WebSocket chat rooms with message history.
- Reporting & dispute workflow for safety and trust.
- Freelancer dashboard: proposals, active jobs, completed work, portfolio, and skills.
- Persistent light/dark theme support.

## 🛠️ Technology Stack

- Frontend (`main-frontend/`): Next.js 16 (App Router), React 19, TypeScript (strict), Tailwind CSS v4, shadcn/ui + Radix
- Backend (`roll-backend/`): FastAPI, Python 3.12+, SQLAlchemy 2.0 (async), Pydantic v2, PyJWT + bcrypt
- Database: SQLite for local development (default) or PostgreSQL via `asyncpg`
- Real-time: native WebSockets (FastAPI `/ws/room/{room_id}`)
- Package managers: Bun (frontend), uv (backend)

## 📂 Project Structure

```
.
├── main-frontend/              # Next.js 16 frontend (Bun)
│   ├── src/
│   │   ├── app/                # App Router pages (dashboard, jobs, room, profile, ...)
│   │   ├── components/         # Reusable UI components (shadcn/ui in components/ui)
│   │   └── lib/                # Utilities (backend fetch, session, jobs, budget, format)
│   ├── public/                 # Static assets
│   ├── scripts/                # Small self-check scripts (e.g. check-budget.ts)
│   ├── next.config.ts
│   ├── doctor.config.json
│   └── package.json
├── roll-backend/               # FastAPI backend (uv)
│   ├── app/
│   │   ├── core/               # Config, DB session, security/JWT helpers
│   │   ├── models/             # SQLAlchemy table definitions
│   │   ├── routers/            # API routers (auth, users, jobs, proposals, notifications, rooms)
│   │   ├── schemas/            # Pydantic request/response schemas
│   │   ├── services/           # Domain services (e.g. room access/manager)
│   │   └── main.py             # FastAPI app entry point
│   ├── tests/                  # pytest suite
│   ├── pyproject.toml
│   └── uv.lock
├── docker-compose.yml          # Runs roll-backend + main-frontend
├── README.md
└── AGENTS.md
```

## 🚀 Quick Start

### Prerequisites

- [Bun](https://bun.sh/docs/installation) v1.0+
- [uv](https://docs.astral.sh/uv/) (Python package manager)
- Python 3.12+

### 1. Clone the repository

```bash
git clone https://github.com/mohitjoer/freelance-web.git
cd freelance-web
```

### 2. Backend setup (`roll-backend/`)

```bash
cd roll-backend
cp .env.example .env   # adjust as needed
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

The API will be available at http://localhost:8000 (health check: `GET /health`).

### 3. Frontend setup (`main-frontend/`)

```bash
cd main-frontend
cp .env.example .env.local   # adjust as needed
bun install
bun run dev
```

The frontend will be available at http://localhost:3000.

### Environment variables

**`roll-backend/.env`**

```env
# Use SQLite for local development (default)
DATABASE_URL=sqlite+aiosqlite:///./freelancebase.db

# For PostgreSQL, use:
# DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/freelancebase

JWT_SECRET=replace-with-a-long-random-secret
FRONTEND_ORIGINS=http://localhost:3000
COOKIE_SECURE=false
```

**`main-frontend/.env.local`**

```env
# Server-side backend URL (used by Next.js server components / route handlers)
BACKEND_URL=http://127.0.0.1:8000

# Client-side API + WebSocket base URLs
NEXT_PUBLIC_API_URL=http://localhost:8000
NEXT_PUBLIC_WS_URL=ws://localhost:8000
```

> **Note:** `BACKEND_URL` defaults to `http://127.0.0.1:8000` if unset. The backend defaults to a local SQLite database (`sqlite+aiosqlite:///./freelancebase.db`) and a development JWT secret when `JWT_SECRET` is not provided (set a real secret for any non-local use).

## Scripts

### Frontend (`main-frontend/`)

| Command | Description |
| --- | --- |
| `bun run dev` | Start Next.js dev server (port 3000) |
| `bun run build` | Production build (`next build`) |
| `bun run start` | Serve the production build |
| `bun run lint` | Run ESLint (`eslint .`) |

### Backend (`roll-backend/`)

| Command | Description |
| --- | --- |
| `uv run uvicorn app.main:app --reload --port 8000` | Start FastAPI dev server (port 8000) |
| `uv run pytest -v` | Run backend tests |

## Architecture Notes

- **Split architecture:** `main-frontend/` is a Next.js App Router app; `roll-backend/` is a FastAPI service. The frontend talks to the backend over HTTP (`BACKEND_URL` / `NEXT_PUBLIC_API_URL`) and uses native WebSockets for chat (`NEXT_PUBLIC_WS_URL`).
- **Auth:** JWT-based auth issued by the backend, stored in an HTTP-only cookie (`fb_session`). Frontend server code reads the session via `getUserId()` / `getSessionUser()` in `main-frontend/src/lib/session.ts`, which calls the backend `/api/auth/session`.
- **Database:** SQLAlchemy 2.0 async models in `roll-backend/app/models/tables.py`. Defaults to SQLite locally; set `DATABASE_URL` to a `postgresql+asyncpg://...` URL for PostgreSQL.
- **Real-time chat:** native WebSocket endpoint at `/ws/room/{room_id}` (backend) with a signed room token fetched from `/api/room/{roomId}/socket-token`. The frontend connects from `main-frontend/src/app/room/[roomId]/ChatRoom.tsx`.
- **Remote images:** `main-frontend/next.config.ts` whitelists image hosts. Add new hosts there or `next/image` will fail.
- **Path alias:** `@/*` maps to `./main-frontend/src/*`.

## Code Quality

- Frontend verification: `cd main-frontend && bun run build` then `bun run lint` (and `bun run scripts/check-budget.ts` when touching budget logic).
- Backend verification: `cd roll-backend && uv run pytest -v`.
- `main-frontend/doctor.config.json` configures react-doctor scan overrides.

## Roadmap

- Escrow-style payments and invoicing
- Reviews & ratings expansion
- Notifications center
- Mobile app

## Contributing

Contributions are welcome!

1. Fork the repo and create your branch from `main`
2. Make your changes and verify:
   - `cd roll-backend && uv run pytest -v`
   - `cd main-frontend && bun install --frozen-lockfile && bun run build && bun run lint`
3. Open a Pull Request with a clear description

## Security

Found a vulnerability? Please open a private security advisory or contact the maintainer directly instead of filing a public issue.

## License

Distributed under the MIT License.
