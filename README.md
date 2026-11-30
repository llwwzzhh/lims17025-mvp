# Repository development

## Run the application

1. Copy `.env.example` to `.env`.
2. Replace `POSTGRES_PASSWORD` and `JWT_SECRET` with unique random values. Keep `.env` private; never commit it.
3. Start the services:

```bash
docker compose up --build
```

The API container applies the checked-in Alembic revision before starting FastAPI. For local backend development outside Docker, run `cd backend && alembic upgrade head` before starting Uvicorn.

Web UI: http://localhost:5173  
API docs: http://localhost:8000/docs

The frontend is a React/TypeScript operational dashboard. Use `docker compose exec api python -m app.bootstrap_admin` to create the initial administrator, then sign in through the web UI.

## Database migrations

- Schema creation is no longer performed implicitly by FastAPI startup.
- Use Alembic for all subsequent schema revisions; review generated SQL and test upgrades and downgrades against a disposable database before deployment.
- The first revision is a bootstrap baseline for the repository's current SQLAlchemy metadata. Before treating this branch as a production migration lineage, freeze that baseline as explicit revision operations and validate upgrade paths against both an empty database and a database created by the earlier MVP.
- Back up the database before applying any migration to a real environment.

## Checks

```bash
cd frontend && npm install && npm test && npm run build
cd ../backend && pip install -r requirements.txt && python -m compileall -q app
```

Current tests are a small initial smoke-test foundation. Backend integration tests, CI, durable raw-file storage, report rendering, backup/restore drills, production security hardening, and full intended-use validation are still required. Do not treat this development MVP as a validated production LIMS.
