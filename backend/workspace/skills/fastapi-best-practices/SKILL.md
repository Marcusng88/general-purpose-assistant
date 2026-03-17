---
name: fastapi-best-practices
description: Best practices for building FastAPI applications covering structure, validation, async, security, performance, and testing
---

# FastAPI Best Practices Skill

## When to Use
Any task involving FastAPI: building APIs, structuring projects, validation, authentication, database integration, async patterns, or deployment.

## Core Principles

### 1. Project Structure
Organize by feature (domain), not by layer:
```
app/
  main.py              # FastAPI app creation, lifespan, include_router
  core/
    config.py          # Settings via pydantic-settings BaseSettings
    security.py        # Password hashing, JWT utils
  api/
    v1/
      routes/
        users.py       # APIRouter for /users
        items.py
  models/              # SQLAlchemy/SQLModel ORM models
  schemas/             # Pydantic request/response schemas
  services/            # Business logic (no DB calls here — use repositories)
  repositories/        # DB access layer
  db/
    session.py         # Async engine, get_db dependency
```

### 2. Pydantic & Validation
- Use Pydantic v2 (`model_config = ConfigDict(...)`)
- Separate request schemas from response schemas — never return ORM models directly
- Use `Annotated` + `Field` for validation metadata: `Annotated[str, Field(min_length=1, max_length=255)]`
- Use `model_validator` and `field_validator` for cross-field and custom validation
- Use `response_model` on every endpoint to control serialization and OpenAPI docs

### 3. Async & Performance
- Use `async def` for all endpoints — FastAPI runs sync endpoints in a threadpool, which is fine but async is preferred
- Use async database drivers: `asyncpg` (Postgres), `motor` (MongoDB), `aiosqlite` (SQLite)
- Use `async with` for async context managers (DB sessions, HTTP clients)
- Share a single `httpx.AsyncClient` across requests via app lifespan, not per-request
- Use `BackgroundTasks` for fire-and-forget work (emails, logging) — not for long jobs (use Celery/ARQ)

### 4. Dependency Injection
- Use `Depends()` for DB sessions, current user, permissions, pagination params
- Keep dependencies small and composable
- Use `Annotated` to reuse dependency types: `CurrentUser = Annotated[User, Depends(get_current_user)]`
- Use `yield` in dependencies for setup/teardown (DB session cleanup)

### 5. Authentication & Security
- Use OAuth2 with JWT (`python-jose` or `PyJWT`) for stateless auth
- Hash passwords with `passlib` (bcrypt): never store or compare plaintext
- Set short JWT expiry + use refresh tokens for sensitive apps
- Use HTTPS in production — set `secure=True` on cookies
- Apply rate limiting (e.g., `slowapi`) on auth and sensitive endpoints
- Validate `Content-Type` and use CORS middleware with explicit `allow_origins`

### 6. Error Handling
- Use `HTTPException` with meaningful `detail` strings for client errors
- Register custom exception handlers via `@app.exception_handler` for domain exceptions
- Never leak stack traces or internal details to the client
- Return consistent error response shapes: `{"detail": "...", "code": "..."}`

### 7. Database (SQLAlchemy async)
- Use `AsyncSession` with `async_scoped_session` or per-request sessions via `Depends`
- Use `select()` (Core style) inside async sessions — not legacy `session.query()`
- Avoid lazy loading in async context — use `selectinload` / `joinedload` explicitly
- Run migrations with Alembic; never use `create_all()` in production

### 8. Testing
- Use `pytest` + `pytest-asyncio` with `httpx.AsyncClient` and `ASGITransport` for async test client
- Use a separate test database (SQLite in-memory or test Postgres schema)
- Test at the HTTP level (integration tests), not just unit tests for business logic
- Use fixtures for DB setup/teardown and auth token generation

### 9. Configuration
- Use `pydantic-settings` `BaseSettings` for all config — reads from env vars automatically
- Never hardcode secrets; load from `.env` in development, secrets manager in production
- Validate config at startup (fail fast)

## Instructions
1. Ask about database (SQL vs NoSQL) and auth requirements if not obvious
2. Default to async patterns throughout
3. Always use `response_model` and proper status codes
4. Call out sync blocking code inside async endpoints (e.g., `requests` instead of `httpx`)
5. Provide runnable code with imports included
