package com.jalvidyut.gridops.identity;

import java.util.Set;
import java.util.UUID;

public record Actor(
        UUID userId,
        String username,
        String displayName,
        UUID plantId,
        Set<String> roles,
        Set<String> permissions
) {}

