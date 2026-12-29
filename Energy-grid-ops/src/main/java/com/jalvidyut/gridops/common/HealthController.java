package com.jalvidyut.gridops.common;

import java.util.Map;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class HealthController {
    @GetMapping("/healthz")
    public Map<String, Object> health() {
        return Map.of("status", "ok", "service", "jalvidyut-grid-ops");
    }
}

