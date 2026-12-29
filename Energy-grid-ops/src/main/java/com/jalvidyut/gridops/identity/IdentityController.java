package com.jalvidyut.gridops.identity;

import com.jalvidyut.gridops.common.JwtService;
import com.jalvidyut.gridops.common.PlatformException;
import com.jalvidyut.gridops.identity.IdentityDtos.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.util.List;
import java.util.UUID;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1")
public class IdentityController {
    private final UserRepository users;
    private final PlantRepository plants;
    private final AuditLogRepository auditLogs;
    private final AuthorizationService authorization;
    private final JwtService jwtService;
    private final BCryptPasswordEncoder passwordEncoder = new BCryptPasswordEncoder();

    public IdentityController(
            UserRepository users,
            PlantRepository plants,
            AuditLogRepository auditLogs,
            AuthorizationService authorization,
            JwtService jwtService
    ) {
        this.users = users;
        this.plants = plants;
        this.auditLogs = auditLogs;
        this.authorization = authorization;
        this.jwtService = jwtService;
    }

    @PostMapping("/auth/login")
    public TokenResponse login(@Valid @RequestBody LoginRequest request) {
        User user = users.findByUsername(request.username())
                .filter(User::isActive)
                .orElseThrow(() -> new PlatformException(
                        "AUTHENTICATION_FAILED",
                        "Invalid credentials",
                        HttpStatus.UNAUTHORIZED,
                        null
                ));
        if (!passwordEncoder.matches(request.password(), user.getPasswordHash())) {
            throw new PlatformException(
                    "AUTHENTICATION_FAILED",
                    "Invalid credentials",
                    HttpStatus.UNAUTHORIZED,
                    null
            );
        }
        return new TokenResponse(jwtService.createToken(user.getId()), "Bearer", 30 * 60L);
    }

    @GetMapping("/identity/me")
    public MeResponse me(HttpServletRequest request) {
        Actor actor = authorization.resolveActor(request);
        authorization.requirePermission(actor, "identity", "read");
        return new MeResponse(
                actor.userId(),
                actor.username(),
                actor.displayName(),
                actor.plantId(),
                actor.roles(),
                actor.permissions()
        );
    }

    @GetMapping("/plants")
    public List<PlantResponse> plants(HttpServletRequest request) {
        Actor actor = authorization.resolveActor(request);
        authorization.requirePermission(actor, "plant", "read");
        Plant plant = plants.findById(actor.plantId()).orElseThrow();
        return List.of(new PlantResponse(
                plant.getId(),
                plant.getCode(),
                plant.getName(),
                plant.getTimezone(),
                plant.isActive()
        ));
    }

    @GetMapping("/audit-logs")
    @Transactional(readOnly = true)
    public List<AuditResponse> audit(
            HttpServletRequest request,
            @RequestParam(defaultValue = "50") int limit
    ) {
        Actor actor = authorization.resolveActor(request);
        authorization.requirePermission(actor, "audit", "read");
        int boundedLimit = Math.min(Math.max(limit, 1), 200);
        return auditLogs.findByPlantIdOrderByCreatedAtDesc(
                        actor.plantId(),
                        PageRequest.of(0, boundedLimit)
                )
                .stream()
                .map(entry -> new AuditResponse(
                        entry.getId(),
                        entry.getPlantId(),
                        entry.getAction(),
                        entry.getEntityType(),
                        entry.getEntityId(),
                        entry.getBeforeJson(),
                        entry.getAfterJson(),
                        entry.getReason(),
                        entry.getRequestId(),
                        entry.getSeverity(),
                        entry.getCreatedAt()
                ))
                .toList();
    }
}

