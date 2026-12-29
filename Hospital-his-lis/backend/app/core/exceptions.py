from typing import Any


class WardGridError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class AuthenticationError(WardGridError):
    def __init__(self, message: str = "Invalid credentials") -> None:
        super().__init__("AUTHENTICATION_FAILED", message, status_code=401)


class PermissionDeniedError(WardGridError):
    def __init__(self, permission: str) -> None:
        super().__init__(
            "PERMISSION_DENIED",
            f"Permission '{permission}' is not granted for this branch",
            status_code=403,
            details={"permission": permission},
        )
