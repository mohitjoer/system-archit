# Authentication, 7-Day Sessions & Data Protection

## 1. How Long Does a User Stay Logged In?

A user stays logged in for **7 days** (`60 * 24 * 7 = 10,080` minutes / `604,800` seconds) by default (`ACCESS_TOKEN_EXPIRE_MINUTES` in [../roll-backend/app/core/config.py](../roll-backend/app/core/config.py)).

### How Session Cookies & JWTs Work
1. **Sign-Up / Sign-In (`POST /api/auth/sign-up`, `POST /api/auth/sign-in` in [../roll-backend/app/routers/auth.py](../roll-backend/app/routers/auth.py)):**
   - Passwords are hashed and verified with `bcrypt` offloaded from the asyncio loop via `asyncio.to_thread()` (`hash_password_async` / `verify_password_async` in [../roll-backend/app/core/security.py](../roll-backend/app/core/security.py)).
   - `create_access_token()` signs a stateless **`HS256` JWT** (`type: "access"`) with `exp = now + 7 days`.
   - `_set_session_cookie()` stores that token in an HTTP-only cookie named **`fb_session`**:
     - `httponly=True` (unreadable from browser JavaScript)
     - `samesite="lax"`
     - `secure=COOKIE_SECURE` (`true` over HTTPS / Kubernetes, `false` in local HTTP)
     - `path="/"`
     - `max_age=604800` (**7 days**, so closing and reopening the browser preserves login)
2. **Stateless Multi-Pod Verification (`GET /api/auth/session` & protected routes):**
   - Because sessions are signed JWTs (no session lookup table required), every backend pod verifies `fb_session` independently as long as pods share the same `JWT_SECRET`.
3. **Fixed Window & When Login Ends:**
   - The 7-day expiry is a **fixed window** (it does not auto-extend on page visits).
   - A user stays logged in until one of these happens:
     1. **7 days** elapse after login (`exp` and cookie `max_age` expire).
     2. They sign out (`POST /api/auth/sign-out` deletes the `fb_session` cookie).
     3. They delete/anonymize their account (`DELETE /api/user/me`).
     4. `JWT_SECRET` is rotated on the backend (invalidates all previously issued tokens).

### WebSocket Room Tokens (`2` Hours)
- Connecting to `/ws/room/{room_id}` issues a separate short-lived signed room token (`room_token_ttl_seconds = 7200` = **2 hours**) via `/api/room/{room_id}/socket-token`.
- As long as the user's 7-day `fb_session` is still valid, opening a chat room transparently fetches a fresh 2-hour room token.

---

## 2. CSRF, Encryption & GDPR Controls

- **CSRF Defense ([../roll-backend/app/main.py](../roll-backend/app/main.py)):** `security_and_csrf_middleware` inspects cookie-authenticated state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) without a `Bearer` header and rejects requests with an `Origin` not listed in `FRONTEND_ORIGINS` (`403 Forbidden`).
- **Private Cache Prevention:** Responses under `/api/auth/`, `/api/room/`, `/api/user/me`, `/api/user/export`, `/api/notifications`, and `/api/dashboard` force `Cache-Control: no-store, private` and `Pragma: no-cache`.
- **Auth Rate Limiting:** Both Nginx (`/api/auth/` `10r/s`, `burst=20`) and FastAPI (`SlidingWindowRateLimiter`, default `AUTH_RATE_LIMIT_PER_MINUTE=60` per client IP) throttle auth bursts.
- **Field Encryption at Rest ([../roll-backend/app/core/encryption.py](../roll-backend/app/core/encryption.py)):**
  - Derives two separate 32-byte keys from `DATA_ENCRYPTION_KEY` using HKDF-SHA256:
    - **AES-256-GCM** (with per-record AAD) for encrypting user PII, chat messages, proposals, reviews, and reports.
    - **HMAC-SHA256 blind indexes** (`email_hash`) so account lookups work without storing plaintext emails.
- **GDPR Export & Erasure ([../roll-backend/app/routers/users.py](../roll-backend/app/routers/users.py)):** `GET /api/user/export` returns decrypted user-owned data; `DELETE /api/user/me` erases/anonymizes PII and clears the session cookie.
