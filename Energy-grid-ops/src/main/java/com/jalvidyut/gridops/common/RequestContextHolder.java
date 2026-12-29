package com.jalvidyut.gridops.common;

public final class RequestContextHolder {
    private static final ThreadLocal<String> REQUEST_ID = new ThreadLocal<>();

    private RequestContextHolder() {}

    public static void setRequestId(String requestId) {
        REQUEST_ID.set(requestId);
    }

    public static String requestId() {
        String value = REQUEST_ID.get();
        return value == null ? "" : value;
    }

    public static void clear() {
        REQUEST_ID.remove();
    }
}

