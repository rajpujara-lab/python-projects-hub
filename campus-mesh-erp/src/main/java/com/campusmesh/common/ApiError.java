package com.campusmesh.common;

public record ApiError(
        String code,
        String message,
        Object details,
        String requestId
) {
    public static ApiError of(String code, String message, Object details) {
        return new ApiError(code, message, details, RequestContext.requestId());
    }
}

