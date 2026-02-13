# Tapu Sync Bridge

**Tapu Sync Bridge** is an open-source service that imports Turkish title deed data from an uploaded Microsoft Access `.mdb` file and synchronizes it into a target PostgreSQL database.

The service is designed for this workflow:
- End user uploads only one `.mdb` file from the web UI
- System automatically discovers MDB tables
- Creates target tables if missing (lowercase table names)
- Adds/maintains `durum` status field on all tables
- Enriches `zeminhisse` from external cadastral source (`tk_parsel`)
- Streams progress and step logs to UI in real time via SSE

---

## Project Name

This repository is intended to be published as:

- **Name:** `tapu-sync-bridge`
- **Suggested GitHub URL:** `https://github.com/barisariburnu/tapu-sync-bridge`

---

## Features

- Upload-driven synchronization (`.mdb` input)
- Two-database architecture:
  - **Target PostgreSQL**: where MDB-derived tables are stored/synced
  - **Source PostgreSQL**: where cadastral `tk_parsel` lives
- Automatic schema creation/update from MDB metadata
- Lowercase table/column normalization in target
- Per-table synchronization semantics:
  1. Exists in MDB, not in target -> insert and set `durum=1`
  2. Missing in MDB, exists in target -> set `durum=0`
  3. Exists in both -> update values and keep `durum=1`
- `zeminhisse` enrichment:
  - Match `zeminhisse.zeminref` with `tk_parsel.tapuzeminref`
  - Write `kadastroid = tk_parsel.fid`
  - Write `geometry = tk_parsel.geom`
- Large data handling with chunked staging/merge flow
- Real-time UI progress logs (SSE)

---

## Tech Stack

- Python 3.11+
- FastAPI
- psycopg (PostgreSQL)
- PostGIS (for `geometry`)
- mdbtools (`mdb-tables`, `mdb-schema`, `mdb-export`)
- Docker / Docker Compose

---

## Repository Structure

```text
app/
  main.py          # FastAPI app, routes, static UI mount
  jobs.py          # Background job management
  sync.py          # Core synchronization engine
  mdb.py           # MDB discovery/export utilities
  db.py            # DB helpers (source/target)
  events.py        # SSE event broker
  config.py        # Environment configuration
  static/index.html
Dockerfile
docker-compose.yml
.env.example
README.md
```

---

## Configuration

Copy `.env.example` to `.env` and update values:

```env
APP_NAME=tapu-sync-bridge
LOG_LEVEL=INFO
UPLOAD_DIR=./uploads
CHUNK_SIZE=5000

TARGET_PG_DSN=postgresql://postgres:postgres@target-db:5432/target
TARGET_SCHEMA=public

SOURCE_PG_DSN=postgresql://postgres:postgres@source-db:5432/tkgm
SOURCE_SCHEMA=public
SOURCE_PARSEL_TABLE=tk_parsel
```

Notes:
- `TARGET_PG_DSN`: destination DB for synchronized MDB tables
- `SOURCE_PG_DSN`: cadastral source DB that contains `tk_parsel`
- PostGIS should be available in target DB (service tries `CREATE EXTENSION IF NOT EXISTS postgis`)

---

## Run with Docker

```bash
docker compose up --build
```

Service URL:
- `http://localhost:8080`

---

## End-User Flow (UI)

1. Open `/`
2. Select `.mdb` file
3. Click upload/start
4. Watch live events:
   - job state (`queued/running/done/failed`)
   - table start/end
   - chunk staging progress
   - enrichment step logs
   - inserted/updated/deactivated counts

---

## API

### Health
- `GET /health`

### Create job (upload MDB)
- `POST /api/jobs` with `multipart/form-data` (`file`)

### Job status
- `GET /api/jobs/{job_id}`

### SSE events
- `GET /api/jobs/{job_id}/events`

---

## Development

Install:

```bash
pip install -e .
```

Run locally:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8080
```

Quick syntax check:

```bash
python -m compileall app
```

---

## Open-Source Notes

- License: MIT (see `LICENSE`)
- Contributions are welcome (see `CONTRIBUTING.md`)
- Community standards: `CODE_OF_CONDUCT.md`

---

## Security

Do not commit real credentials in `.env`.
Use environment variables/secrets in production deployments.

---

## Maintainer

- GitHub: [@barisariburnu](https://github.com/barisariburnu)
