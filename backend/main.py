from contextlib import asynccontextmanager
from fastapi import FastAPI, APIRouter
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime, timezone
import uvicorn

from backend.config import settings
from backend.db import init_db_pool, close_db_pool
from backend.routers import (
    auth,
    stats,
    bookings,
    fleet,
    services,
    airports,
    service_areas,
    pricing,
    contacts,
    pages,
    media,
    settings as app_settings,
    activity,
    chat,
    payments
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Initialize asyncpg connection pool
    await init_db_pool()
    yield
    # Shutdown: Close connection pool
    await close_db_pool()

app = FastAPI(
    title="Everest Executive Limousine API",
    description="High-performance asynchronous FastAPI REST backend for Everest Executive Limousine platform, connected to PostgreSQL.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# CORS Middleware - Restrict to configured origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Health check
@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "Everest Executive Limousine FastAPI Server",
        "database": f"PostgreSQL ({settings.PGDATABASE})",
        "docs": "/docs",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

# Mount all routers under /api
api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(stats.router)
api_router.include_router(bookings.router)
api_router.include_router(fleet.router)
api_router.include_router(services.router)
api_router.include_router(airports.router)
api_router.include_router(service_areas.router)
api_router.include_router(pricing.router)
api_router.include_router(contacts.router)
api_router.include_router(pages.router)
api_router.include_router(media.router)
api_router.include_router(app_settings.router)
api_router.include_router(activity.router)
api_router.include_router(chat.router)
api_router.include_router(payments.router)

app.include_router(api_router)

if __name__ == "__main__":
    uvicorn.run("backend.main:app", host="0.0.0.0", port=settings.PORT, reload=True)
