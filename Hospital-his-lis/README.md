# wardgrid-his

Production-oriented Hospital and Diagnostic Operations System. The current
delivery implements Steps 1 and 2: foundation, branch-scoped RBAC,
break-the-glass access, and immutable auditing. Later clinical, LIS, pharmacy,
billing, and roster domains will be added behind explicit domain services and
events.

## Structure

```text
Hospital-his-lis/
|-- backend/
|   |-- alembic/
|   |   |-- versions/
|   |   `-- env.py
|   |-- app/
|   |   |-- core/
|   |   |-- domains/
|   |   |   `-- identity/
|   |   `-- main.py
|   `-- tests/
|-- .env.example
|-- docker-compose.yml
`-- README.md
```

## Run locally

1. Copy `.env.example` to `.env` and replace both placeholders with locally
   generated development values.
2. Run PostgreSQL:

   ```powershell
   docker compose up -d postgres
   ```

3. Install and migrate:

   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   alembic upgrade head
   ```

4. Seed deterministic synthetic identities. The seed password is intentionally
   required rather than embedded in source:

   ```powershell
   $env:SEED_DEFAULT_PASSWORD = "<choose-a-local-development-password>"
   python seed.py
   ```

5. Start the API and run tests:

   ```powershell
   uvicorn app.main:app --reload
   pytest
   ```

API documentation is available at `http://localhost:8000/docs`. Protected
requests require `Authorization: Bearer <token>` and an `X-Branch-Id` matching
one of the actor's branch roles.

## Security and audit rules

- Authentication uses signed, expiring JWT bearer tokens.
- Every protected endpoint resolves permissions from `user_branch_roles`.
- Audit entries are inserted in the same transaction as the corresponding
  change.
- PostgreSQL rejects `UPDATE` and `DELETE` operations on `audit_logs`.
- Break-glass records require a reason and expire after 30 minutes.
- No production patient data or embedded credentials are included.

