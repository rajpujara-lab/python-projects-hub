package com.campusmesh.identity;

import java.util.Set;
import java.util.UUID;

public record Actor(
        UUID userId,
        String username,
        String displayName,
        UUID campusId,
        UUID departmentId,
        Set<String> roles,
        Set<String> permissions
) {}

