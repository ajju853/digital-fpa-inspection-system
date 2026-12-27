"""DEF-007: dev CORS defaults include :8082 + 127.0.0.1 variants,
production stays fail-closed (no silent localhost allow-list)."""
import pytest

from app.config import DEV_CORS_ORIGINS, Settings, validate_production_settings

STRONG = "x" * 40


def test_dev_defaults_include_8082_and_loopback_variants():
    settings = Settings(environ={"APP_ENV": "development"})
    assert settings.cors_origins == list(DEV_CORS_ORIGINS)
    for origin in ("http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:8081", "http://127.0.0.1:8081",
                   "http://localhost:8082", "http://127.0.0.1:8082"):
        assert origin in settings.cors_origins
    assert "*" not in settings.cors_origins


def test_explicit_cors_origins_override_dev_defaults():
    settings = Settings(environ={
        "APP_ENV": "development",
        "CORS_ORIGINS": "http://127.0.0.1:9999"})
    assert settings.cors_origins == ["http://127.0.0.1:9999"]


def test_production_without_cors_origins_fails_closed():
    settings = Settings(environ={
        "APP_ENV": "production", "JWT_SECRET": STRONG})
    # Dev localhost defaults must NOT leak into production.
    assert settings.cors_origins == []
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validate_production_settings(settings)


def test_production_with_explicit_origin_boots():
    settings = validate_production_settings(Settings(environ={
        "APP_ENV": "production", "JWT_SECRET": STRONG,
        "CORS_ORIGINS": "https://fpa.example.com"}))
    assert settings.cors_origins == ["https://fpa.example.com"]
