import os
from functools import lru_cache


class Settings:
    app_name = "Digital FPA Inspection Management System"
    api_prefix = "/api/v1"
    database_url = os.getenv("DATABASE_URL", "sqlite:///./fpa.db")
    jwt_secret = os.getenv("JWT_SECRET", "dev-only-change-me-in-production-please-32ch")
    jwt_algorithm = "HS256"
    access_token_minutes = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
    refresh_token_days = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
    storage_dir = os.getenv("STORAGE_DIR", "./storage")
    cors_origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:8081").split(",")
    max_photo_bytes = int(os.getenv("MAX_PHOTO_BYTES", str(10 * 1024 * 1024)))
    login_rate_limit = int(os.getenv("LOGIN_RATE_LIMIT", "20"))  # per minute per IP+username


@lru_cache
def get_settings() -> Settings:
    return Settings()
