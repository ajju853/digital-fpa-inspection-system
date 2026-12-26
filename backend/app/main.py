import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .database import Base, SessionLocal, engine
from .deps import ApiError, error_response
from .routers_auth import router as auth_router
from .routers_inspections import router as inspections_router
from .routers_master import router as master_router
from .routers_platform import router as platform_router

settings = get_settings()
app = FastAPI(title="Digital FPA Inspection Management System API",
              version="1.0.0",
              description="First Piece Approval inspections: machines/QR, 20 checkpoints, "
                          "3-barcode traceability, photo evidence, quality review, reports.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-Id"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Response-Time-Ms"] = str(round((time.perf_counter() - start) * 1000, 1))
    return response


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    return error_response(request, exc.status_code, exc.code, exc.message, exc.details)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    fields: dict[str, list[str]] = {}
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"] if p != "body")
        fields.setdefault(loc or "body", []).append(err["msg"])
    return error_response(request, 422, "VALIDATION_ERROR", "Validation failed",
                          {"fields": fields})


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    return error_response(request, 500, "INTERNAL_ERROR",
                          "Internal server error; quote request_id for support")


for r in (auth_router, master_router, inspections_router, platform_router):
    app.include_router(r, prefix=settings.api_prefix)


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)
    from .seed import seed
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()
