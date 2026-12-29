package com.jalvidyut.gridops.identity;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.jalvidyut.gridops.common.JwtService;
import com.jalvidyut.gridops.common.RequestContextHolder;
import java.sql.SQLException;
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
    @Autowired PlantRepository plants;
    @Autowired UserRepository users;
    @Autowired RoleRepository roles;
    @Autowired PermissionRepository permissions;
    @Autowired UserPlantRoleRepository assignments;
    @Autowired AuditLogRepository auditLogs;
    @Autowired AuditService auditService;
    @Autowired JwtService jwtService;
    @Autowired JdbcTemplate jdbc;

    private Plant central;
    private Plant riverside;
    private User doctor;

    @BeforeEach
    void setUp() {
        jdbc.execute("DROP TRIGGER IF EXISTS audit_update_block");
        jdbc.execute("DROP TRIGGER IF EXISTS audit_delete_block");
        auditLogs.deleteAll();
        assignments.deleteAll();
        users.deleteAll();
        roles.deleteAll();
        permissions.deleteAll();
        plants.deleteAll();

        central = plants.save(new Plant(
                UUID.nameUUIDFromBytes("plant:CENTRAL".getBytes()),
                "CENTRAL",
                "Synthetic Central",
                "Asia/Kathmandu"
        ));
        riverside = plants.save(new Plant(
                UUID.nameUUIDFromBytes("plant:RIVERSIDE".getBytes()),
                "RIVERSIDE",
                "Synthetic Riverside",
                "Asia/Kathmandu"
        ));

        Permission identityRead = permissions.save(
                new Permission(UUID.randomUUID(), "identity", "read")
        );
        Permission auditRead = permissions.save(
                new Permission(UUID.randomUUID(), "audit", "read")
        );
        Permission plantRead = permissions.save(
                new Permission(UUID.randomUUID(), "plant", "read")
        );

        Role doctorRole = new Role(UUID.randomUUID(), "doctor", "Synthetic doctor");
        doctorRole.getPermissions().add(identityRead);
        doctorRole.getPermissions().add(plantRead);
        doctorRole = roles.save(doctorRole);

        Role auditorRole = new Role(UUID.randomUUID(), "auditor", "Synthetic auditor");
        auditorRole.getPermissions().add(auditRead);
        auditorRole.getPermissions().add(plantRead);
        roles.save(auditorRole);

        doctor = users.save(new User(
                UUID.randomUUID(),
                "doctor.central",
                "Synthetic Doctor",
                "doctor.central@example.invalid",
                new BCryptPasswordEncoder().encode(PASSWORD)
        ));
        assignments.save(new UserPlantRole(
                UUID.randomUUID(),
                doctor.getId(),
                central.getId(),
                doctorRole.getId()
        ));

        jdbc.execute(
                "CREATE TRIGGER IF NOT EXISTS audit_update_block "
                        + "BEFORE UPDATE ON audit_logs "
                        + "FOR EACH ROW CALL 'com.jalvidyut.gridops.identity.AuditBlockTrigger'"
        );
        jdbc.execute(
                "CREATE TRIGGER IF NOT EXISTS audit_delete_block "
                        + "BEFORE DELETE ON audit_logs "
                        + "FOR EACH ROW CALL 'com.jalvidyut.gridops.identity.AuditBlockTrigger'"
        );
    }

    @Test
    void healthReturnsRequestId() throws Exception {
        mockMvc.perform(get("/healthz").header("X-Request-Id", "health-request"))
                .andExpect(status().isOk())
                .andExpect(header().string("X-Request-Id", "health-request"))
                .andExpect(jsonPath("$.service").value("jalvidyut-grid-ops"));
    }

    @Test
    void loginAndPlantScopedMeWork() throws Exception {
        MvcResult login = mockMvc.perform(post("/api/v1/auth/login")
                        .header("X-Request-Id", "login-request")
                        .contentType("application/json")
                        .content("""
                                {"username":"doctor.central","password":"Synthetic-password-123"}
                                """))
                .andExpect(status().isOk())
                .andReturn();

        JsonNode json = objectMapper.readTree(login.getResponse().getContentAsString());
        String token = json.get("accessToken").asText();

        mockMvc.perform(get("/api/v1/identity/me")
                        .header("Authorization", "Bearer " + token)
                        .header("X-Plant-Id", central.getId())
                        .header("X-Request-Id", "me-request"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.plantId").value(central.getId().toString()))
                .andExpect(jsonPath("$.roles[0]").exists());

        mockMvc.perform(get("/api/v1/plants")
                        .header("Authorization", "Bearer " + token)
                        .header("X-Plant-Id", riverside.getId()))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("PERMISSION_DENIED"))
                .andExpect(jsonPath("$.requestId").isNotEmpty());
    }

    @Test
    void auditIsCreatedWithRequestContextAndCannotBeMutated() {
        String previous = RequestContextHolder.requestId();
        RequestContextHolder.setRequestId("audit-request");
        Actor actor = new Actor(
                doctor.getId(),
                doctor.getUsername(),
                doctor.getDisplayName(),
                central.getId(),
                java.util.Set.of("doctor"),
                java.util.Set.of("plant:read")
        );

        AuditLog entry = auditService.append(
                actor,
                "plant:test",
                "plant",
                central.getId().toString(),
                null,
                java.util.Map.of("code", central.getCode()),
                "Routine foundation test",
                "NORMAL"
        );

        assertThat(entry.getRequestId()).isEqualTo("audit-request");
        assertThat(entry.getPlantId()).isEqualTo(central.getId());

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
        if (previous != null) {
            RequestContextHolder.setRequestId(previous);
        } else {
            RequestContextHolder.clear();
        }
    }
}
