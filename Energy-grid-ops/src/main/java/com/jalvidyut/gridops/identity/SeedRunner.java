package com.jalvidyut.gridops.identity;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

@Component
public class SeedRunner implements ApplicationRunner {
    private final PlantRepository plants;
    private final UserRepository users;
    private final RoleRepository roles;
    private final PermissionRepository permissions;
    private final UserPlantRoleRepository assignments;
    private final String seedPassword;

    public SeedRunner(
            PlantRepository plants,
            UserRepository users,
            RoleRepository roles,
            PermissionRepository permissions,
            UserPlantRoleRepository assignments,
            @Value("${SEED_DEFAULT_PASSWORD:}") String seedPassword
    ) {
        this.plants = plants;
        this.users = users;
        this.roles = roles;
        this.permissions = permissions;
        this.assignments = assignments;
        this.seedPassword = seedPassword;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        if (seedPassword.isBlank()) {
            return;
        }
        if (seedPassword.length() < 12) {
            throw new IllegalStateException(
                    "SEED_DEFAULT_PASSWORD must contain at least 12 characters"
            );
        }

        Map<String, SetPermissions> roleDefinitions = new LinkedHashMap<>();
        roleDefinitions.put("administrator", new SetPermissions("*:*"));
        roleDefinitions.put("control_room", new SetPermissions(
                "identity:read", "plant:read", "asset:read", "unit:update",
                "outage:create", "telemetry:read"
        ));
        roleDefinitions.put("hydrologist", new SetPermissions(
                "identity:read", "plant:read", "telemetry:read", "telemetry:estimate",
                "outage:read"
        ));
        roleDefinitions.put("maintenance", new SetPermissions(
                "identity:read", "plant:read", "asset:read", "ptw:create",
                "ptw:approve", "loto:create"
        ));
        roleDefinitions.put("metering", new SetPermissions(
                "identity:read", "plant:read", "meter:read", "meter:reconcile",
                "jmr:sign", "jmr:lock"
        ));
        roleDefinitions.put("settlement", new SetPermissions(
                "identity:read", "plant:read", "settlement:read",
                "settlement:create", "adjustment:create"
        ));
        roleDefinitions.put("auditor", new SetPermissions(
                "identity:read", "plant:read", "audit:read"
        ));

        Map<String, UUID> permissionIds = new LinkedHashMap<>();
        for (SetPermissions set : roleDefinitions.values()) {
            for (String key : set.values()) {
                if (key.equals("*:*")) {
                    continue;
                }
                String[] parts = key.split(":", 2);
                String resource = parts[0];
                String action = parts[1];
                UUID id = UUID.nameUUIDFromBytes(("permission:" + key).getBytes());
                Permission permission = permissions
                        .findByResourceAndAction(resource, action)
                        .orElse(new Permission(id, resource, action));
                permissions.save(permission);
                permissionIds.put(key, permission.getId());
            }
        }

        Map<String, Role> seededRoles = new LinkedHashMap<>();
        for (var entry : roleDefinitions.entrySet()) {
            String roleName = entry.getKey();
            UUID roleId = UUID.nameUUIDFromBytes(("role:" + roleName).getBytes());
            Role role = roles.findByName(roleName)
                    .orElse(new Role(roleId, roleName, "Synthetic " + roleName + " role"));
            if (entry.getValue().values().contains("*:*")) {
                UUID wildcardId = UUID.nameUUIDFromBytes("permission:*:*".getBytes());
                Permission wildcard = permissions
                        .findByResourceAndAction("*", "*")
                        .orElse(new Permission(wildcardId, "*", "*"));
                permissions.save(wildcard);
                role.getPermissions().add(wildcard);
            } else {
                for (String key : entry.getValue().values()) {
                    Permission permission = permissions.findById(permissionIds.get(key)).orElseThrow();
                    role.getPermissions().add(permission);
                }
            }
            roles.save(role);
            seededRoles.put(roleName, role);
        }

        for (String code : List.of("TRISULI", "KHIMTI")) {
            UUID plantId = UUID.nameUUIDFromBytes(("plant:" + code).getBytes());
            Plant plant = plants.findByCode(code)
                    .orElse(new Plant(
                            plantId,
                            code,
                            code.equals("TRISULI")
                                    ? "Synthetic Trisuli Hydropower Plant"
                                    : "Synthetic Khimti Hydropower Plant",
                            "Asia/Kathmandu"
                    ));
            plants.save(plant);

            BCryptPasswordEncoder encoder = new BCryptPasswordEncoder();
            String passwordHash = encoder.encode(seedPassword);
            for (String roleName : roleDefinitions.keySet()) {
                String username = roleName + "." + code.toLowerCase();
                UUID userId = UUID.nameUUIDFromBytes(("user:" + username).getBytes());
                User user = users.findByUsername(username)
                        .orElse(new User(
                                userId,
                                username,
                                "Synthetic " + roleName,
                                username + "@example.invalid",
                                passwordHash
                        ));
                user.setPasswordHash(passwordHash);
                users.save(user);

                UUID assignmentId = UUID.nameUUIDFromBytes(
                        ("assignment:" + userId + ":" + plant.getId()).getBytes()
                );
                boolean assigned = assignments.findAll().stream()
                        .anyMatch(row -> row.getUserId().equals(userId)
                                && row.getPlantId().equals(plant.getId())
                                && row.getRoleId().equals(seededRoles.get(roleName).getId()));
                if (!assigned) {
                    assignments.save(new UserPlantRole(
                            assignmentId,
                            user.getId(),
                            plant.getId(),
                            seededRoles.get(roleName).getId()
                    ));
                }
            }
        }
    }

    private record SetPermissions(java.util.Set<String> values) {
        SetPermissions(String... values) {
            this(java.util.Set.of(values));
        }
    }
}

