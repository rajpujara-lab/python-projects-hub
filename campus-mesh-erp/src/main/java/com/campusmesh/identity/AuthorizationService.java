package com.campusmesh.identity;

import com.campusmesh.common.JwtService;
import com.campusmesh.common.PlatformException;
import jakarta.servlet.http.HttpServletRequest;
import java.time.Instant;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AuthorizationService {
    private final JwtService jwtService;
    private final UserRepository users;
    private final CampusRepository campuses;
    private final DepartmentRepository departments;
    private final UserCampusRoleRepository assignments;
    private final RoleRepository roles;

    public AuthorizationService(
            JwtService jwtService,
            UserRepository users,
            CampusRepository campuses,
            DepartmentRepository departments,
            UserCampusRoleRepository assignments,
            RoleRepository roles
    ) {
        this.jwtService = jwtService;
        this.users = users;
        this.campuses = campuses;
        this.departments = departments;
        this.assignments = assignments;
        this.roles = roles;
    }

    @Transactional(readOnly = true)
    public Actor resolveActor(HttpServletRequest request) {
        String authorization = request.getHeader("Authorization");
        if (authorization == null || !authorization.startsWith("Bearer ")) {
            throw authentication("Bearer token is required");
        }

        UUID campusId;
        UUID departmentId = null;
        try {
            campusId = UUID.fromString(request.getHeader("X-Campus-Id"));
        } catch (RuntimeException exception) {
            throw denied("campus:scope");
        }
        String departmentHeader = request.getHeader("X-Department-Id");
        if (departmentHeader != null && !departmentHeader.isBlank()) {
            try {
                departmentId = UUID.fromString(departmentHeader);
            } catch (RuntimeException exception) {
                throw denied("department:scope");
            }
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

        Campus campus = campuses.findById(campusId)
                .filter(Campus::isActive)
                .orElseThrow(() -> denied("campus:scope"));

        if (departmentId != null) {
            Department department = departments.findById(departmentId)
                    .orElseThrow(() -> denied("department:scope"));
            if (!department.getCampusId().equals(campus.getId())) {
                throw denied("department:scope");
            }
        }

        var roleAssignments = assignments.findActiveByUserAndCampus(
                userId,
                campus.getId(),
                Instant.now()
        );

        Set<String> roleNames = new HashSet<>();
        Set<String> permissions = new HashSet<>();
        for (UserCampusRole assignment : roleAssignments) {
            if (departmentId != null
                    && assignment.getDepartmentId() != null
                    && !assignment.getDepartmentId().equals(departmentId)) {
                continue;
            }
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
            throw denied("campus:access");
        }

        return new Actor(
                user.getId(),
                user.getUsername(),
                user.getDisplayName(),
                campus.getId(),
                departmentId,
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
                "Permission '" + permission + "' is not granted for this campus",
                HttpStatus.FORBIDDEN,
                Map.of("permission", permission)
        );
    }
}

