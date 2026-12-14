# AGENTS.md

## Commands

### Frontend (`main-frontend/`, package manager: **Bun**)

`bun.lock` is the source of truth (CI uses `bun install --frozen-lockfile`).

```bash
cd main-frontend
bun run dev     # Next.js dev server (port 3000)
bun run build   # next build
bun run lint    # eslint .
```

### Backend (`roll-backend/`, package manager: **uv**)

```bash
cd roll-backend
uv sync                                           # install deps
uv run uvicorn app.main:app --reload --port 8000  # FastAPI dev server (port 8000)
uv run pytest -v                                  # run tests
```

Verification (both must pass): `cd roll-backend && uv run pytest -v` and `cd main-frontend && bun run build && bun run lint`. Also run `bun run scripts/check-budget.ts` in `main-frontend/` when touching budget logic.

## Environment

### Backend (`roll-backend/.env`)

- `DATABASE_URL` — SQLAlchemy async DB URL. Defaults to `sqlite+aiosqlite:///./freelancebase.db` for local dev; use `postgresql+asyncpg://...` for PostgreSQL.
- `JWT_SECRET` — secret for signing JWTs (set a real value outside local dev).
- `FRONTEND_ORIGINS` — comma-separated CORS origins (default `http://localhost:3000`).
- `COOKIE_SECURE` — set `true` when serving over HTTPS.

### Frontend (`main-frontend/.env.local`)

- `BACKEND_URL` — server-side backend base URL (defaults to `http://127.0.0.1:8000`).
- `NEXT_PUBLIC_API_URL` — client-side API base URL (e.g. `http://localhost:8000`).
- `NEXT_PUBLIC_WS_URL` — client-side WebSocket base URL (e.g. `ws://localhost:8000`).

## Architecture

- **Split repo:** `main-frontend/` (Next.js 16, App Router, React 19, TypeScript strict, Tailwind v4) + `roll-backend/` (FastAPI, Python 3.12+, SQLAlchemy 2.0 async, Pydantic v2).
- **Frontend → backend:** server components/routes call the backend via `backendFetch()` (`main-frontend/src/lib/backend.ts`) which forwards cookies to `BACKEND_URL`. Client code uses `NEXT_PUBLIC_API_URL` / `NEXT_PUBLIC_WS_URL`.
- **Auth:** JWT issued by the backend, stored as an HTTP-only cookie (`fb_session`). Use `getUserId()` / `getSessionUser()` from `main-frontend/src/lib/session.ts` for session checks in server components/routes (they call `GET /api/auth/session` on the backend). Backend auth logic lives in `roll-backend/app/core/security.py` and `roll-backend/app/routers/auth.py`.
- **Database:** SQLAlchemy async models in `roll-backend/app/models/tables.py`, sessions in `roll-backend/app/core/db.py`. SQLite by default; PostgreSQL supported via `asyncpg` (set `DATABASE_URL`).
- **Real-time chat:** native WebSocket endpoint `GET /ws/room/{room_id}` in `roll-backend/app/routers/rooms.py`, authorized with a signed room token from `/api/room/{room_id}/socket-token`. The frontend client connects in `main-frontend/src/app/room/[roomId]/ChatRoom.tsx`. Room access rules live in `roll-backend/app/services/room_service.py`.
- **API surface (backend):** routers under `roll-backend/app/routers/` — `auth`, `users`, `jobs`, `proposals`, `notifications`, `rooms`.
- **UI:** shadcn/ui components live in `main-frontend/src/components/ui`; Tailwind v4.
- Path alias `@/*` → `./src/*` (within `main-frontend/`).

## Gotchas

- **Tailwind v4 ignores `tailwind.config.ts` unless `globals.css` has `@config "../../tailwind.config.ts"`.**
  That directive is load-bearing: without it the whole token set (`--ink`, `--canvas`, `--hairline`,
  `--primary`, `--surface-soft`, `--cat-*`) never generates a utility, so `text-ink` / `bg-canvas` /
  `border-hairline` silently no-op and the entire UI renders flat and unstyled. If colours ever
  "stop working" repo-wide, check that line first.
- Colour tokens defined as `hsl(var(--x))` (no `<alpha-value>`) still support `/opacity` modifiers —
  Tailwind emits a `color-mix(in oklab, ...)` fallback. Opacity works, but it is not the fast path.
- `@apply` inside `@layer utilities` cannot reference config-only utilities (e.g.
  `@apply border-hairline` throws `Cannot apply unknown utility class`). Use raw CSS in that case.
- `next.config.ts` whitelists remote image hosts (cloudinary, picsum). Add new image hosts there or `next/image` fails.
- Landing-page imagery is deliberately product-led (no stock photos). Do not reintroduce stock-photo covers.
- Category tiles link via `/jobs/open?category=<Term>` (substring match, so "design" also matches
  "Web Design"), not `?search=`. The full filter set is `?search= &category= &min= &max=
  &budgetType= &sort= &page=`.
- **Never duplicate the open-jobs query.** `main-frontend/src/lib/jobs.ts#queryOpenJobs` is the single
  implementation; both the `/jobs/open` server component and `GET /api/jobs/open` call it.
  Filtering happens in Mongo-shaped query params translated to the backend API, not in the component — `OpenJobsContent` is a thin URL-driven view.
- `budget` is split across three fields: `budget` (number), `budgetType` (`'fixed' | 'hourly'`,
  defaults to `'fixed'` so pre-existing rows need no migration) and optional `budgetMax`. Always
  render with `formatBudget()` from `main-frontend/src/lib/budget.ts`, never `$${job.budget}`.
- Budget filters compare against `budgetCeiling` (the top of an hourly range), so a `$25-40/hr`
  job matches a "up to $40" filter.
- Run `bun run scripts/check-budget.ts` (in `main-frontend/`) after touching `src/lib/budget.ts` — it is the only self-check in the repo.
- The frontend has no direct DB access; all persistent data flows through the FastAPI backend.
- Backend DB tables are created on startup (`init_db()` in lifespan); tests use in-memory SQLite.
- Local SQLite DB files (`*.db`, `*.sqlite*`) are gitignored.

## Known tech debt

- `no-nested-card-surface` (11) — cards inside cards on dashboard/job/room pages. Needs real
  hierarchy decisions per screen, not a mechanical pass.
- `duplicate-jsx-subtree` (12) + `no-high-complexity-react-function` (3) — de-duplicate
  `jobfinshed.tsx` / `completedjob.tsx` and split `ClientDashboard`, `viewproposal` `ProposalCard`.
- `no-uniform-feature-card-grid` (3), `no-excessive-card-surfaces` (2), `no-flat-page-type-scale`,
  `no-cramped-container-padding` (3) — subjective layout preferences.
