package com.jalvidyut.gridops.common;

import java.util.Map;

public record ApiError(
        String code,
        String message,
        Object details,
        String requestId
) {
    public static ApiError of(String code, String message, Object details) {
        return new ApiError(code, message, details, RequestContextHolder.requestId());
    }
}
