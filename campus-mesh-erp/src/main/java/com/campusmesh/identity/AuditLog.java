package com.campusmesh.identity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.Instant;
import java.util.UUID;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

@Entity
@Table(name = "audit_logs")
public class AuditLog {
    @Id
    private UUID id;
    @Column(nullable = false)
    private UUID actorUserId;
    @Column(nullable = false, length = 100)
    private String actorRole;
    @Column(nullable = false)
    private UUID campusId;
    private UUID departmentId;
    @Column(nullable = false, length = 100)
    private String action;
    @Column(nullable = false, length = 100)
    private String entityType;
    @Column(nullable = false, length = 100)
    private String entityId;
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(columnDefinition = "JSONB")
    private String beforeJson;
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(columnDefinition = "JSONB")
    private String afterJson;
    private String reason;
    @Column(nullable = false, length = 64)
    private String requestId;
    @Column(nullable = false, length = 16)
    private String severity = "NORMAL";
    @Column(nullable = false)
    private Instant createdAt = Instant.now();

    protected AuditLog() {}

    public AuditLog(
            UUID actorUserId,
            String actorRole,
            UUID campusId,
            UUID departmentId,
            String action,
            String entityType,
            String entityId,
            String beforeJson,
            String afterJson,
            String reason,
            String requestId,
            String severity
    ) {
        this.id = UUID.randomUUID();
        this.actorUserId = actorUserId;
        this.actorRole = actorRole;
        this.campusId = campusId;
        this.departmentId = departmentId;
        this.action = action;
        this.entityType = entityType;
        this.entityId = entityId;
        this.beforeJson = beforeJson;
        this.afterJson = afterJson;
        this.reason = reason;
        this.requestId = requestId;
        this.severity = severity;
    }

    public UUID getId() { return id; }
    public UUID getCampusId() { return campusId; }
    public UUID getDepartmentId() { return departmentId; }
    public String getAction() { return action; }
    public String getEntityType() { return entityType; }
    public String getEntityId() { return entityId; }
    public String getBeforeJson() { return beforeJson; }
    public String getAfterJson() { return afterJson; }
    public String getReason() { return reason; }
    public String getRequestId() { return requestId; }
    public String getSeverity() { return severity; }
    public Instant getCreatedAt() { return createdAt; }
}

