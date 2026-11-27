# Contributing

1. Create PostgreSQL databases `agents` and `agents_test` (see README).
2. `cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt`
3. Backend tests (from repo root): `TEST_DATABASE_URL=postgresql+psycopg://… backend/.venv/bin/python -m pytest`
4. Evaluation: `cd backend && python -m scripts.evaluate --no-persist`
5. Frontend: `cd frontend && npm ci && npm run lint && npm run build`
6. E2E: `cd tests/e2e && npm ci && npx playwright install chromium && PYTHON=$PWD/../../backend/.venv/bin/python npm test`

Rules: keep agents' scopes minimal, never add a write path that bypasses the approval gate, add a scenario for every
new behaviour, and do not commit real customer data or secrets (CI runs gitleaks).
