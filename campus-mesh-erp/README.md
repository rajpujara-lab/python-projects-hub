# campus-mesh-erp

Java/Spring Boot modular monolith for a multi-campus school and university ERP.

This delivery implements Steps 1–2:

- Spring Boot, JPA, Flyway, PostgreSQL and Redis configuration
- Campus-scoped RBAC and JWT authentication
- Optional department scope in role assignments
- Request-ID middleware and uniform error envelopes
- Append-only transactional audit logging
- PostgreSQL trigger blocking audit updates and deletes

No Docker files are included. PostgreSQL and Redis are configured through
environment variables and external services.

## Run

Set environment variables before starting:

```text
DATABASE_URL=jdbc:postgresql://localhost:5432/campusmesh
DATABASE_USERNAME=<development-user>
DATABASE_PASSWORD=<development-password>
REDIS_HOST=localhost
REDIS_PORT=6379
JWT_SECRET=<32-plus-character-local-secret>
```

Build and test:

```powershell
cd campus-mesh-erp
.\mvnw.cmd test
.\mvnw.cmd spring-boot:run
```

Protected requests require `Authorization: Bearer <token>`,
`X-Campus-Id: <UUID>`, and an optional `X-Department-Id: <UUID>`.

