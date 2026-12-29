package com.jalvidyut.gridops.identity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "user_plant_roles")
public class UserPlantRole {
    @Id
    private UUID id;

    @Column(nullable = false)
    private UUID userId;

    @Column(nullable = false)
    private UUID plantId;

    @Column(nullable = false)
    private UUID roleId;

    @Column(nullable = false)
    private Instant validFrom = Instant.now();

    private Instant validUntil;

    protected UserPlantRole() {}

    public UserPlantRole(UUID id, UUID userId, UUID plantId, UUID roleId) {
        this.id = id;
        this.userId = userId;
        this.plantId = plantId;
        this.roleId = roleId;
    }

    public UUID getUserId() { return userId; }
    public UUID getPlantId() { return plantId; }
    public UUID getRoleId() { return roleId; }
    public Instant getValidFrom() { return validFrom; }
    public Instant getValidUntil() { return validUntil; }
}

