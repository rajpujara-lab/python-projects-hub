package com.campusmesh.identity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.util.UUID;

@Entity
@Table(name = "departments")
public class Department {
    @Id
    private UUID id;
    @Column(nullable = false)
    private UUID campusId;
    private UUID facultyId;
    @Column(nullable = false, length = 32)
    private String code;
    @Column(nullable = false, length = 200)
    private String name;
    @Column(name = "is_active", nullable = false)
    private boolean active = true;

    protected Department() {}

    public Department(UUID id, UUID campusId, String code, String name) {
        this.id = id;
        this.campusId = campusId;
        this.code = code;
        this.name = name;
    }

    public UUID getId() { return id; }
    public UUID getCampusId() { return campusId; }
}

