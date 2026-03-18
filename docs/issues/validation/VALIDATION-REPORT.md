# Validation Report

**Date**: 2026-03-18
**Scope**: All 8 microservices (user, product, order, payment, delivery, search, review, notification)

---

## Summary

| Severity | Count | Fixed | Open |
|----------|-------|-------|------|
| Critical | 1     | 1     | 0    |
| High     | 2     | 2     | 0    |
| Medium   | 4     | 0     | 4    |
| Low      | 2     | 0     | 2    |

---

## Issues

### V-001: Docker image tag corruption with buildx
- **Severity**: Critical
- **File**: `Makefile` (line 37)
- **Issue**: When Docker Desktop uses buildx as the default builder, `docker build -t ecommerce/product-service:test` produces a corrupted tag `ecommerce/product-serviceest` because the `:t` sequence is interpreted as an escape character by the terminal/buildx interaction. The `--load` flag is also missing, so images may not be loaded into the local daemon. Evidence: corrupted images `ecommerce/*-serviceest:latest` were found in the local Docker image list.
- **Fix**: Changed `docker build` to `docker buildx build --load` in the Makefile build target. Removed all 7 corrupted images from local Docker daemon. Rebuilt all 8 services with correct tags.
- **Status**: Fixed

### V-002: Missing `__init__.py` files in 3 services
- **Severity**: High
- **File**: `services/order-service/src/middleware/__init__.py`, `services/payment-service/src/middleware/__init__.py`, `services/search-service/src/middleware/__init__.py`, `services/search-service/src/repositories/__init__.py`
- **Issue**: Empty `middleware/` directories in order-service, payment-service, and search-service, plus empty `repositories/` directory in search-service, were missing `__init__.py`. While these directories currently have no Python files, the missing `__init__.py` breaks Python package convention and would cause `ModuleNotFoundError` if modules are added later.
- **Fix**: Created `__init__.py` in all 4 directories.
- **Status**: Fixed

### V-003: Missing `.dockerignore` files in all services
- **Severity**: High
- **File**: All 8 service directories
- **Issue**: No `.dockerignore` files existed, causing `__pycache__/`, `*.pyc`, `.pytest_cache/`, `tests/`, `.env` files, and `.git/` to be included in Docker build context. This increases build time, image size, and risks leaking sensitive `.env` files into images.
- **Fix**: Created `.dockerignore` for all 8 services excluding `__pycache__`, `*.pyc`, `*.pyo`, `.pytest_cache`, `.mypy_cache`, `.venv`, `venv`, `.env`, `.env.*`, `tests/`, `*.egg-info`, `.git`, `.gitignore`.
- **Status**: Fixed

### V-004: Hardcoded default secrets in config.py files
- **Severity**: Medium
- **File**: Multiple `src/config.py` files across all services
- **Issue**: Default values for sensitive settings are hardcoded in source code:
  - `JWT_SECRET: str = "super-secret-key-change-in-production"` (user, product, delivery, review, search, notification)
  - `JWT_SECRET: str = "your-secret-key"` (order, payment)
  - `PG_API_KEY/SECRET: str = "mock-pg-api-key"` (payment)
  - `KAKAO_API_KEY: str = "mock-kakao-api-key"` (notification)
  - `SMS_API_KEY: str = "mock-sms-api-key"` (notification)
  These defaults are overridden by environment variables in production (via Kubernetes secrets), but having them in code is a security concern if containers run without proper env vars.
- **Fix**: N/A -- documented only. Production Helm charts reference Kubernetes secrets correctly. Consider removing defaults or using sentinel values that cause immediate startup failure.
- **Status**: Open

### V-005: Dev secrets.yaml committed to Git
- **Severity**: Medium
- **File**: `environments/dev/secrets.yaml`
- **Issue**: Plain-text Kubernetes Secret with `DATABASE_PASSWORD`, `RABBITMQ_PASSWORD`, `JWT_SECRET`, and `PG_API_KEY/SECRET` values is tracked in Git. The `.gitignore` excludes `*-secrets.yaml` but explicitly includes `environments/dev/secrets.yaml` via `!environments/dev/secrets.yaml`.
- **Fix**: N/A -- documented only. The file contains dev-only mock values with "change-me" markers. Staging and prod use SealedSecrets properly. Consider using SealedSecrets for dev as well, or removing from Git tracking.
- **Status**: Open

### V-006: Inconsistent config.py across services
- **Severity**: Medium
- **File**: `services/product-service/src/config.py`, `services/user-service/src/config.py`
- **Issue**: product-service and user-service configs lack `SERVICE_VERSION` field (other 6 services have it). product-service and user-service also lack `env_prefix` in `model_config` (other 6 services use prefixes like `ORDER_`, `PAYMENT_`, etc.), meaning their env vars are unprefixed and could collide in shared environments.
- **Fix**: N/A -- documented only. Not a runtime issue but reduces consistency and could cause env var conflicts.
- **Status**: Open

### V-007: Inconsistent JWT_SECRET default values
- **Severity**: Medium
- **File**: `services/order-service/src/config.py`, `services/payment-service/src/config.py`
- **Issue**: order-service and payment-service use `JWT_SECRET: str = "your-secret-key"` while other services use `"super-secret-key-change-in-production"`. In development without env vars, services would fail to validate each other's JWT tokens.
- **Fix**: N/A -- documented only. In Kubernetes, all services share the same JWT_SECRET from `ecommerce-common-secrets`.
- **Status**: Open

### V-008: CORS allows all origins
- **Severity**: Low
- **File**: `services/delivery-service/src/main.py`, `services/notification-service/src/main.py`, `services/review-service/src/main.py`, `services/search-service/src/main.py`
- **Issue**: These 4 services configure `allow_origins=["*"]` in CORSMiddleware. While acceptable for development, this should be restricted in production.
- **Fix**: N/A -- documented only. Consider making CORS origins configurable via Settings.
- **Status**: Open

### V-009: Test dependencies included in production requirements.txt
- **Severity**: Low
- **File**: All 8 services' `requirements.txt`
- **Issue**: `pytest` and `pytest-asyncio` are listed in the main `requirements.txt` and installed in production Docker images. These should be in a separate `requirements-dev.txt` to reduce image size and attack surface.
- **Fix**: N/A -- documented only. Consider splitting into `requirements.txt` and `requirements-dev.txt`.
- **Status**: Open

---

## Validation Results

### Docker Image Builds (all 8 services)
| Service | Build | Tag Correct | Import Test | Uvicorn Startup |
|---------|-------|-------------|-------------|-----------------|
| user-service | PASS | PASS | PASS | PASS (fails on DB connect - expected) |
| product-service | PASS | PASS | PASS | PASS (fails on DB connect - expected) |
| order-service | PASS | PASS | PASS | PASS (fails on DB connect - expected) |
| payment-service | PASS | PASS | PASS | PASS (fails on DB connect - expected) |
| delivery-service | PASS | PASS | PASS | PASS (full startup, graceful shutdown) |
| search-service | PASS | PASS | PASS | PASS (fails on ES connect - expected) |
| review-service | PASS | PASS | PASS | PASS (full startup, graceful shutdown) |
| notification-service | PASS | PASS | PASS | PASS (full startup, graceful shutdown) |

### Helm Chart Validation (all 8 services)
All 8 Helm charts pass `helm template` validation successfully.

### Requirements.txt Consistency
All services use compatible pinned versions. Common dependencies are aligned:
- fastapi==0.115.6, uvicorn==0.34.0, pydantic==2.10.3, pydantic-settings==2.7.0
- sqlalchemy==2.0.36, asyncpg==0.30.0 (7 services, search-service excluded)
- aio-pika==9.5.1, redis==5.2.1, structlog==24.4.0, httpx==0.28.1
- OpenTelemetry stack: api/sdk==1.29.0, instrumentation-fastapi==0.50b0
- search-service additionally has elasticsearch[async]==8.17.0
- user-service additionally has passlib[bcrypt]==1.7.4, bcrypt==4.2.1, pydantic[email]
- notification-service additionally has aiosmtplib==3.0.2

### Python Package Structure
All `__init__.py` files present for active packages. 4 missing files in empty directories were created (V-002).

### Missing File References
No missing files found. All imports resolve to existing source files.
