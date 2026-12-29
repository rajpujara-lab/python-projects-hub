package com.jalvidyut.gridops.identity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import jakarta.persistence.UniqueConstraint;
import java.util.UUID;

@Entity
@Table(
        name = "permissions",
        uniqueConstraints = @UniqueConstraint(
                name = "uq_permission_resource_action",
                columnNames = {"resource", "action"}
        )
)
public class Permission {
    @Id
    private UUID id;

    @Column(nullable = false, length = 100)
    private String resource;

    @Column(nullable = false, length = 100)
    private String action;

    protected Permission() {}

    public Permission(UUID id, String resource, String action) {
        this.id = id;
        this.resource = resource;
        this.action = action;
    }

    public UUID getId() { return id; }
    public String getResource() { return resource; }
    public String getAction() { return action; }

    public String key() {
        return resource + ":" + action;
    }
}

