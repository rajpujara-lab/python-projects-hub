package com.campusmesh.identity;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.time.Instant;
import java.util.Set;
import java.util.UUID;

public final class IdentityDtos {
    private IdentityDtos() {}

    public record LoginRequest(
            @NotBlank @Size(max = 100) String username,
            @NotBlank @Size(max = 128) String password
    ) {}

    public record TokenResponse(String accessToken, String tokenType, long expiresIn) {}

    public record MeResponse(
            UUID userId,
            String username,
            String displayName,
            UUID campusId,
            UUID departmentId,
            Set<String> roles,
            Set<String> permissions
    ) {}

    public record CampusResponse(
            UUID id,
            String code,
            String name,
            String timezone,
            boolean active
    ) {}

    public record AuditResponse(
            UUID id,
            UUID campusId,
            UUID departmentId,
            String action,
            String entityType,
            String entityId,
            String beforeJson,
            String afterJson,
            String reason,
            String requestId,
            String severity,
            Instant createdAt
    ) {}
}

