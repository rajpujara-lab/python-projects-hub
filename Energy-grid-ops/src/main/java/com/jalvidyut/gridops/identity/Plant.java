package com.jalvidyut.gridops.identity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "plants")
public class Plant {
    @Id
    private UUID id;

    @Column(nullable = false, unique = true, length = 32)
    private String code;

    @Column(nullable = false, length = 200)
    private String name;

    @Column(nullable = false, length = 64)
    private String timezone = "Asia/Kathmandu";

    @Column(name = "is_active", nullable = false)
    private boolean active = true;

    @Column(nullable = false)
    private Instant createdAt = Instant.now();

    protected Plant() {}

    public Plant(UUID id, String code, String name, String timezone) {
        this.id = id;
        this.code = code;
        this.name = name;
        this.timezone = timezone;
    }

    public UUID getId() { return id; }
    public String getCode() { return code; }
    public String getName() { return name; }
    public String getTimezone() { return timezone; }
    public boolean isActive() { return active; }
    public Instant getCreatedAt() { return createdAt; }
}

