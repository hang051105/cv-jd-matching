# Docker setup

For a new installation, follow the numbered clean-install procedure in [README.md](README.md#cai-dat-sach-bang-docker). Run all commands from the extracted project root. Do not use the historical migration instructions for a new installation.

## Requirements

- Docker Engine/Desktop with Linux containers and Compose; x86-64 CPU.
- Internet for initial image/dependency/model downloads; models and dependencies are not in the source ZIP.
- Private .env copied from .env.example, with a random JWT_SECRET of at least 32 bytes.
- Free local ports: frontend 5173, backend 8000, MongoDB 27018 (customizable in .env).

## Build and test

```sh
docker compose config --quiet
docker compose --profile test build backend-tests frontend-tests
docker compose --profile test run --rm --no-deps backend-tests
docker compose --profile test run --rm --no-deps frontend-tests
```

The test stage includes all scripts, selected pipeline configuration and tests/fixtures. The production stage includes only the explicit operational script list in Dockerfile, runtime code and reference snapshots; it excludes experiment scripts and test fixtures.

For local offline tools/tests only, use Python 3.11+ in a virtual environment. To use CPU PyTorch, install it before the project requirements:

```sh
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements-data.txt
python -m pytest tests/unit -q -p no:cacheprovider
```

## Operations

```sh
docker compose ps
docker compose logs --tail=100 backend frontend mongodb
docker compose exec -T backend python -m scripts.ocr_runtime_smoke
docker compose exec -T backend python -m scripts.semantic_runtime_smoke
```

Run only one backend writer process for each database/upload-storage pair. Windows native backend writers are unsupported. Do not scale backend replicas or set multiple uvicorn workers.

The `reference-init` service initializes taxonomy 4.3.0 and language conversion 1.0.0 for a clean database before the backend starts. An existing published default is preserved. When semantic matching is enabled, the service prepares and verifies MiniLM in the persistent cache. Use `docker compose logs reference-init` to inspect initialization.

Preserve MongoDB volumes and the matching uploads directory together. docker compose down stops the stack; down -v destroys named volumes and must not be used when data should be retained. Keep private backups separately from the source submission.
