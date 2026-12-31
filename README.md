# BillingPanel

Self-hosted panel that keeps an eye on payments across hosting providers:
balances, top-ups, charges, and forecasts for prepaid (pay-as-you-go) and
fixed-cycle billing, with Telegram notifications.

Designed for Selectel, Cloud.ru and FirstVDS (all balance-based) with a
pluggable provider adapter architecture for other hosters.

## Stack

- Backend: Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, APScheduler
- Bot: aiogram 3 (Telegram)
- Frontend: React + Vite + TypeScript (bundled into the backend image)
- DB: PostgreSQL 16

## Layout

```
backend/       FastAPI app, DB models, migrations, scheduler, Telegram bot
frontend/      React SPA (built at image build time, served by the app)
docker-compose.yml
.env.example   template for local secrets (never commit a real .env)
```

## Quick start (local)

```bash
cp .env.example .env          # fill real values
docker compose up -d --build  # db + app + bot
```

The app publishes port 8000 on the Docker host (fronted by the local
reverse proxy) and serves both the SPA and `/api`.

Dev mode without Docker: run `uvicorn app.main:app --reload` from `backend/`
with `DATABASE_URL=postgresql+asyncpg://...` and `cd frontend && npm install
&& npm run dev` (Vite proxies `/api` to localhost:8000).

## Deployment (home server)

```bash
git clone <this repo>
cp .env.example .env   # real values, e.g. generated with openssl rand -hex 32
docker compose up -d --build
```

Expose it through the existing Caddy on the host:

```caddyfile
billing.example.com {
    reverse_proxy localhost:8000
}
```

HTTPS is handled by Caddy. The panel has its own single-user login
(`ADMIN_USERNAME` / `ADMIN_PASSWORD`).

## Security notes

- This repository is public: real secrets live only in `.env` on the server.
- `.env` and runtime data are gitignored; `.env.example` holds placeholders.
- Admin password and DB password are supplied via environment variables.

## Roadmap

1. Skeleton: compose, models, auth, CRUD, dashboard (this phase)
2. Provider adapters: Selectel Billing API, Cloud.ru Billing API, FirstVDS BILLmanager
3. Forecasts: burn rate, balance depletion date, thresholds
4. Telegram notifications
5. IMAP billing-email parser (optional)
6. Charts, CSV export, backups
