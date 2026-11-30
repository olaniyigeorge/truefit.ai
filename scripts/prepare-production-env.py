#!/usr/bin/env python3
"""Validate the production backend environment and prepare Vite build vars."""

from __future__ import annotations

import sys
from pathlib import Path

from dotenv import dotenv_values


def main() -> int:
    if len(sys.argv) != 4:
        print(
            "usage: prepare-production-env.py BACKEND_ENV FRONTEND_ENV FRONTEND_DIR",
            file=sys.stderr,
        )
        return 2
    backend_env = Path(sys.argv[1])
    frontend_env_path = Path(sys.argv[2])
    frontend_dir = Path(sys.argv[3])
    backend = {key: (value or "").strip() for key, value in dotenv_values(backend_env).items()}
    frontend = {
        key: (value or "").strip() for key, value in dotenv_values(frontend_env_path).items()
    }

    required = [
        "DATABASE_URL",
        "REDIS_URL",
        "APP_SECRET_KEY",
        "WEBRTC_TOKEN_SECRET",
        "GEMINI_API_KEY",
        "FIREBASE_PROJECT_ID",
    ]
    frontend_required = [
        "VITE_FIREBASE_API_KEY",
        "VITE_FIREBASE_AUTH_DOMAIN",
        "VITE_FIREBASE_PROJECT_ID",
        "VITE_FIREBASE_MESSAGE_SENDER_ID",
        "VITE_FIREBASE_APP_ID",
        "VITE_FIREBASE_STORAGE_BUCKET",
    ]
    problems = [
        f"{key} is missing from backend environment" for key in required if not backend.get(key)
    ]
    problems.extend(
        f"{key} is missing from frontend environment"
        for key in frontend_required
        if not frontend.get(key)
    )
    problems.extend(
        f"{key} still has a template value"
        for key in required
        if "change_me" in backend.get(key, "").lower()
        or backend.get(key, "").lower().startswith("your_")
    )
    problems.extend(
        f"{key} still has a template value"
        for key in frontend_required
        if "change_me" in frontend.get(key, "").lower()
        or frontend.get(key, "").lower().startswith("your_")
    )
    for key in ("APP_SECRET_KEY", "WEBRTC_TOKEN_SECRET"):
        if backend.get(key, "").startswith("CHANGE_ME") or len(backend.get(key, "")) < 32:
            problems.append(f"{key} must be a generated secret of at least 32 characters")
    if backend.get("ENV", "").lower() != "prod":
        problems.append("ENV must be set to prod")
    if backend.get("AUTH_MODE", "").lower() != "jwt":
        problems.append("AUTH_MODE must be jwt for a production launch")
    origins = {origin.strip().rstrip("/") for origin in backend.get("CORS_ORIGINS", "").split(",")}
    if (
        not backend.get("CLIENT_DOMAIN")
        or backend.get("CLIENT_DOMAIN", "").rstrip("/") not in origins
    ):
        problems.append("CORS_ORIGINS must include CLIENT_DOMAIN")
    if "*" in origins:
        problems.append("CORS_ORIGINS must not use a wildcard in production")
    storage_provider = backend.get("STORAGE_PROVIDER", "").lower()
    if storage_provider not in {"gcs", "local"}:
        problems.append("STORAGE_PROVIDER must be gcs or local")
    if storage_provider == "gcs" and not backend.get("GCS_BUCKET"):
        problems.append("GCS_BUCKET is required when STORAGE_PROVIDER=gcs")
    if storage_provider == "gcs" and "CHANGE_ME" in backend.get("GCS_BUCKET", ""):
        problems.append("GCS_BUCKET still has a template value")
    if storage_provider == "local" and not backend.get("LOCAL_STORAGE_DIR"):
        problems.append("LOCAL_STORAGE_DIR is required when STORAGE_PROVIDER=local")
    if frontend.get("VITE_FIREBASE_PROJECT_ID") != backend.get("FIREBASE_PROJECT_ID"):
        problems.append("VITE_FIREBASE_PROJECT_ID must match FIREBASE_PROJECT_ID")
    if "CHANGE_ME" in backend.get("DATABASE_URL", ""):
        problems.append("DATABASE_URL must point to the production PostgreSQL database")

    if problems:
        print("Production environment validation failed:", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 1

    frontend_dir.mkdir(parents=True, exist_ok=True)
    frontend_env = frontend_dir / ".env.production.local"
    names = [
        "VITE_PUBLIC_API_URL",
        "VITE_PUBLIC_WS_URL",
        "VITE_FIREBASE_API_KEY",
        "VITE_FIREBASE_AUTH_DOMAIN",
        "VITE_FIREBASE_PROJECT_ID",
        "VITE_FIREBASE_MESSAGE_SENDER_ID",
        "VITE_FIREBASE_APP_ID",
        "VITE_FIREBASE_STORAGE_BUCKET",
    ]
    frontend_env.write_text("".join(f"{name}={frontend.get(name, '')}\n" for name in names))
    print("Production settings validated; frontend build environment prepared.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
