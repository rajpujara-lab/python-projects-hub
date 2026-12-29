# jalvidyut-grid-ops

Java/Spring Boot modular monolith for a multi-plant hydropower operations and
PPA settlement platform.

The repository starts with Steps 1 and 2:

- Spring Boot, JPA, Flyway, PostgreSQL configuration
- Plant-scoped RBAC and JWT authentication
- Request-ID middleware and uniform error envelopes
- Append-only audit logging with a PostgreSQL trigger
- Deterministic identity seed for two synthetic plants

Later steps will add assets, PTW/LOTO, telemetry, metering, settlement, and the
role-specific frontend.

## Build and run

Runtime PostgreSQL settings are environment variables; no credentials are
stored in source:

```powershell
cd Energy-grid-ops
.\mvnw.cmd test
.\mvnw.cmd spring-boot:run
```

Set `DATABASE_URL`, `JWT_SECRET`, and `SEED_DEFAULT_PASSWORD` before the
application or seed runner starts.

Protected requests require:

```text
Authorization: Bearer <token>
X-Plant-Id: <UUID>
X-Request-Id: <optional request ID>
```

