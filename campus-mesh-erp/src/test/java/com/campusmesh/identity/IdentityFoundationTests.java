package com.campusmesh.identity;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.campusmesh.common.JwtService;
import com.campusmesh.common.RequestContext;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

@SpringBootTest
@AutoConfigureMockMvc
@ActiveProfiles("test")
class IdentityFoundationTests {
    private static final String PASSWORD = "Synthetic-password-123";

    @Autowired MockMvc mockMvc;
    @Autowired ObjectMapper objectMapper;
    @Autowired CampusRepository campuses;
    @Autowired DepartmentRepository departments;
    @Autowired UserRepository users;
    @Autowired RoleRepository roles;
    @Autowired PermissionRepository permissions;
    @Autowired UserCampusRoleRepository assignments;
    @Autowired AuditLogRepository auditLogs;
    @Autowired AuditService auditService;
    @Autowired JwtService jwtService;
    @Autowired JdbcTemplate jdbc;

    private Campus central;
    private Campus east;
    private Department centralDepartment;
    private User lecturer;

    @BeforeEach
    void setUp() {
        jdbc.execute("DROP TRIGGER IF EXISTS audit_update_block");
        jdbc.execute("DROP TRIGGER IF EXISTS audit_delete_block");
        auditLogs.deleteAll();
        assignments.deleteAll();
        users.deleteAll();
        roles.deleteAll();
        permissions.deleteAll();
        departments.deleteAll();
        campuses.deleteAll();

        central = campuses.save(new Campus(
                UUID.nameUUIDFromBytes("campus:CENTRAL".getBytes()),
                "CENTRAL",
                "Synthetic Central Campus",
                "Asia/Kathmandu"
        ));
        east = campuses.save(new Campus(
                UUID.nameUUIDFromBytes("campus:EAST".getBytes()),
                "EAST",
                "Synthetic East Campus",
                "Asia/Kathmandu"
        ));
        centralDepartment = departments.save(new Department(
                UUID.randomUUID(),
                central.getId(),
                "CS",
                "Synthetic Computer Science"
        ));

        Permission identityRead = permissions.save(
                new Permission(UUID.randomUUID(), "identity", "read")
        );
        Permission campusRead = permissions.save(
                new Permission(UUID.randomUUID(), "campus", "read")
        );
        Permission auditRead = permissions.save(
                new Permission(UUID.randomUUID(), "audit", "read")
        );

        Role lecturerRole = new Role(UUID.randomUUID(), "lecturer", "Synthetic lecturer");
        lecturerRole.getPermissions().add(identityRead);
        lecturerRole.getPermissions().add(campusRead);
        lecturerRole = roles.save(lecturerRole);

        Role auditorRole = new Role(UUID.randomUUID(), "auditor", "Synthetic auditor");
        auditorRole.getPermissions().add(auditRead);
        auditorRole.getPermissions().add(campusRead);
        roles.save(auditorRole);

        lecturer = users.save(new User(
                UUID.randomUUID(),
                "lecturer.central",
                "Synthetic Lecturer",
                "lecturer.central@example.invalid",
                new BCryptPasswordEncoder().encode(PASSWORD)
        ));
        assignments.save(new UserCampusRole(
                UUID.randomUUID(),
                lecturer.getId(),
                central.getId(),
                centralDepartment.getId(),
                lecturerRole.getId()
        ));

        jdbc.execute(
                "CREATE TRIGGER IF NOT EXISTS audit_update_block "
                        + "BEFORE UPDATE ON audit_logs "
                        + "FOR EACH ROW CALL 'com.campusmesh.identity.AuditBlockTrigger'"
        );
        jdbc.execute(
                "CREATE TRIGGER IF NOT EXISTS audit_delete_block "
                        + "BEFORE DELETE ON audit_logs "
                        + "FOR EACH ROW CALL 'com.campusmesh.identity.AuditBlockTrigger'"
        );
    }

    @Test
    void healthReturnsRequestId() throws Exception {
        mockMvc.perform(get("/healthz").header("X-Request-Id", "health-request"))
                .andExpect(status().isOk())
                .andExpect(header().string("X-Request-Id", "health-request"))
                .andExpect(jsonPath("$.service").value("campus-mesh-erp"));
    }

    @Test
    void loginAndCampusScopedMeWork() throws Exception {
        MvcResult login = mockMvc.perform(post("/api/v1/auth/login")
                        .header("X-Request-Id", "login-request")
                        .contentType("application/json")
                        .content("""
                                {"username":"lecturer.central","password":"Synthetic-password-123"}
                                """))
                .andExpect(status().isOk())
                .andReturn();

        JsonNode json = objectMapper.readTree(login.getResponse().getContentAsString());
        String token = json.get("accessToken").asText();

        mockMvc.perform(get("/api/v1/identity/me")
                        .header("Authorization", "Bearer " + token)
                        .header("X-Campus-Id", central.getId())
                        .header("X-Department-Id", centralDepartment.getId())
                        .header("X-Request-Id", "me-request"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.campusId").value(central.getId().toString()))
                .andExpect(jsonPath("$.departmentId").value(centralDepartment.getId().toString()));

        mockMvc.perform(get("/api/v1/campuses")
                        .header("Authorization", "Bearer " + token)
                        .header("X-Campus-Id", east.getId()))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("PERMISSION_DENIED"))
                .andExpect(jsonPath("$.requestId").isNotEmpty());
    }

    @Test
    void auditIsTransactionalAndCannotBeMutated() {
        RequestContext.setRequestId("audit-request");
        Actor actor = new Actor(
                lecturer.getId(),
                lecturer.getUsername(),
                "Synthetic Lecturer",
                central.getId(),
                centralDepartment.getId(),
                java.util.Set.of("lecturer"),
                java.util.Set.of("campus:read")
        );

        AuditLog entry = auditService.append(
                actor,
                "campus:test",
                "campus",
                central.getId().toString(),
                null,
                Map.of("code", central.getCode()),
                "Routine foundation test",
                "NORMAL"
        );

        assertThat(entry.getRequestId()).isEqualTo("audit-request");
        assertThat(entry.getCampusId()).isEqualTo(central.getId());

        try {
            jdbc.update("UPDATE audit_logs SET action = ?", "tampered");
            throw new AssertionError("audit update was not blocked");
        } catch (RuntimeException expected) {
            assertThat(expected.getMessage()).contains("append-only");
        }

        try {
            jdbc.update("DELETE FROM audit_logs");
            throw new AssertionError("audit delete was not blocked");
        } catch (RuntimeException expected) {
            assertThat(expected.getMessage()).contains("append-only");
        }
        RequestContext.clear();
    }
}

