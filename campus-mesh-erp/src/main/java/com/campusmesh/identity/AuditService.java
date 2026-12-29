package com.campusmesh.identity;

import com.campusmesh.common.RequestContext;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AuditService {
    private final AuditLogRepository repository;
    private final ObjectMapper objectMapper;

    public AuditService(AuditLogRepository repository, ObjectMapper objectMapper) {
        this.repository = repository;
        this.objectMapper = objectMapper;
    }

    @Transactional
    public AuditLog append(
            Actor actor,
            String action,
            String entityType,
            String entityId,
            Object before,
            Object after,
            String reason,
            String severity
    ) {
        AuditLog entry = new AuditLog(
                actor.userId(),
                String.join(",", actor.roles()),
                actor.campusId(),
                actor.departmentId(),
                action,
                entityType,
                entityId,
                json(before),
                json(after),
                reason,
                RequestContext.requestId(),
                severity
        );
        return repository.save(entry);
    }

    private String json(Object value) {
        if (value == null) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(value);
        } catch (JsonProcessingException exception) {
            throw new IllegalArgumentException("Cannot serialize audit JSON", exception);
        }
    }
}

