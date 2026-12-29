package com.jalvidyut.gridops.identity;

import com.jalvidyut.gridops.common.JwtService;
import com.jalvidyut.gridops.common.PlatformException;
import jakarta.servlet.http.HttpServletRequest;
import java.time.Instant;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AuthorizationService {
    private final JwtService jwtService;
    private final UserRepository users;
    private final PlantRepository plants;
    private final UserPlantRoleRepository assignments;
    private final RoleRepository roles;

    public AuthorizationService(
            JwtService jwtService,
            UserRepository users,
            PlantRepository plants,
            UserPlantRoleRepository assignments,
            RoleRepository roles
    ) {
        this.jwtService = jwtService;
        this.users = users;
        this.plants = plants;
        this.assignments = assignments;
        this.roles = roles;
    }

    @Transactional(readOnly = true)
    public Actor resolveActor(HttpServletRequest request) {
        String authorization = request.getHeader("Authorization");
        if (authorization == null || !authorization.startsWith("Bearer ")) {
            throw authentication("Bearer token is required");
        }

        UUID plantId;
        try {
            plantId = UUID.fromString(request.getHeader("X-Plant-Id"));
        } catch (RuntimeException exception) {
            throw denied("plant:scope");
        }

        UUID userId;
        try {
            userId = jwtService.parseUserId(authorization.substring(7).trim());
        } catch (RuntimeException exception) {
            throw authentication("Invalid or expired access token");
        }

        User user = users.findById(userId)
                .filter(User::isActive)
                .orElseThrow(() -> authentication("User is inactive or no longer exists"));

        Plant plant = plants.findById(plantId)
                .filter(Plant::isActive)
                .orElseThrow(() -> denied("plant:scope"));

        var roleAssignments = assignments.findActiveByUserAndPlant(
                userId,
                plant.getId(),
                Instant.now()
        );
        if (roleAssignments.isEmpty()) {
            throw denied("plant:access");
        }

        Set<String> roleNames = new HashSet<>();
        Set<String> permissions = new HashSet<>();
        for (UserPlantRole assignment : roleAssignments) {
            Role role = roles.findById(assignment.getRoleId()).orElse(null);
            if (role == null) {
                continue;
            }
            roleNames.add(role.getName());
            for (Permission permission : role.getPermissions()) {
                permissions.add(permission.key());
            }
        }

        if (roleNames.isEmpty()) {
            throw denied("plant:access");
        }

        return new Actor(
                user.getId(),
                user.getUsername(),
                user.getDisplayName(),
                plant.getId(),
                Set.copyOf(roleNames),
                Set.copyOf(permissions)
        );
    }

    public void requirePermission(Actor actor, String resource, String action) {
        String required = resource + ":" + action;
        if (!actor.permissions().contains(required) && !actor.permissions().contains("*:*")) {
            throw denied(required);
        }
    }

    private PlatformException authentication(String message) {
        return new PlatformException(
                "AUTHENTICATION_FAILED",
                message,
                HttpStatus.UNAUTHORIZED,
                null
        );
    }

    private PlatformException denied(String permission) {
        return new PlatformException(
                "PERMISSION_DENIED",
                "Permission '" + permission + "' is not granted for this plant",
                HttpStatus.FORBIDDEN,
                java.util.Map.of("permission", permission)
        );
    }
}

