# Everest Executive Limousine — FastAPI Backend

High-performance asynchronous **FastAPI** REST backend for **Everest Executive Limousine**, backed by **PostgreSQL** (`asyncpg`), built-in in-memory data caching, JWT security, and transactional email notifications.

---

## Tech Stack

- **Framework:** FastAPI (Python 3.12+)
- **ASGI Server:** Uvicorn with WatchFiles live reload
- **Database Driver:** `asyncpg` (Asynchronous connection pool with automatic NUMERIC-to-float & date/time serialization)
- **Validation:** Pydantic v2 & Pydantic-Settings
- **Security:** Bcrypt password hashing & PyJWT Bearer authentication
- **Caching Layer:** High-speed in-memory TTL cache with automatic invalidation on mutations and standard HTTP `Cache-Control` headers
- **Documentation:** Auto-generated interactive Swagger UI (`/docs`) and ReDoc (`/redoc`)

---

## Directory Structure

```
├── backend/
│   ├── main.py                # FastAPI entrypoint, CORS, lifespan pool, /health, /api router
│   ├── config.py              # Environment settings (PostgreSQL, JWT, SMTP, Port)
│   ├── db.py                  # asyncpg pool lifecycle & query execution helpers
│   ├── dependencies.py        # Token verification & role-based authentication
│   ├── utils/
│   │   ├── cache.py           # In-memory TTL cache & invalidation manager
│   │   ├── email.py           # Transactional HTML email dispatcher with sent_emails_log
│   │   ├── logger.py          # Asynchronous PostgreSQL activity logging (activity_logs)
│   │   └── security.py        # Bcrypt hashing & PyJWT token generator
│   └── routers/
│       ├── auth.py            # /api/auth (login, logout, me, forgot-password, reset-password)
│       ├── stats.py           # /api/stats (real-time booking, fleet, services, inquiries counts)
│       ├── bookings.py        # /api/bookings (list, create, detail, update, delete, /export CSV)
│       ├── fleet.py           # /api/fleet (cached vehicle fleet CRUD)
│       ├── services.py        # /api/services (cached services with React parameter mapping)
│       ├── airports.py        # /api/airports (cached airport hubs with camelCase keys)
│       ├── service_areas.py   # /api/service-areas (cached operating territories)
│       ├── pricing.py         # /api/pricing (cached custom pricing rules)
│       ├── contacts.py        # /api/contact & /api/messages (inquiries & notes)
│       ├── pages.py           # /api/pages (CMS pages & JSONB sections)
│       ├── media.py           # /api/media (photograph asset library)
│       ├── settings.py        # /api/settings (singleton company info & SEO defaults)
│       ├── activity.py        # /api/activity (administrative audit logs)
│       └── chat.py            # /api/chat (persists into chat_conversations & chat_messages)
├── data/                      # Reference seed JSON datasets
├── scripts/
│   ├── migrate.py             # Idempotent DB sequence reset & migration
│   └── test_api.py            # Automated 15-point end-to-end verification suite
├── requirements.txt           # Python package dependencies
├── .env.example               # Environment variables template
└── README.md
```

---

## Quickstart

### 1. Create and Activate Virtual Environment
```bash
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate
```

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

### 3. Environment Variables
Copy `.env.example` to `.env` and verify your PostgreSQL credentials:
```bash
cp .env.example .env
```

### 4. Start the Server
```bash
# Development with live reloading (Port 5000):
uvicorn backend.main:app --host 0.0.0.0 --port 5000 --reload

# Production:
uvicorn backend.main:app --host 0.0.0.0 --port 5000 --workers 4
```

### 5. Access Interactive API Documentation
- **Swagger UI:** [http://localhost:5000/docs](http://localhost:5000/docs)
- **ReDoc:** [http://localhost:5000/redoc](http://localhost:5000/redoc)
- **Health Check:** [http://localhost:5000/health](http://localhost:5000/health)

---

## Automated Verification Suite

Run the full end-to-end test suite against all 15 endpoints:
```bash
python scripts/test_api.py
```
