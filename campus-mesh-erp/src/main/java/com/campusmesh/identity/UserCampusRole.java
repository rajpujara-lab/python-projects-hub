package com.campusmesh.identity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "user_campus_roles")
public class UserCampusRole {
    @Id
    private UUID id;
    @Column(nullable = false)
    private UUID userId;
    @Column(nullable = false)
    private UUID campusId;
    private UUID departmentId;
    @Column(nullable = false)
    private UUID roleId;
    @Column(nullable = false)
    private Instant validFrom = Instant.now();
    private Instant validUntil;

    protected UserCampusRole() {}

    public UserCampusRole(
            UUID id,
            UUID userId,
            UUID campusId,
            UUID departmentId,
            UUID roleId
    ) {
        this.id = id;
        this.userId = userId;
        this.campusId = campusId;
        this.departmentId = departmentId;
        this.roleId = roleId;
    }

    public UUID getUserId() { return userId; }
    public UUID getCampusId() { return campusId; }
    public UUID getDepartmentId() { return departmentId; }
    public UUID getRoleId() { return roleId; }
    public Instant getValidFrom() { return validFrom; }
    public Instant getValidUntil() { return validUntil; }
}

