class CBSError(Exception):
    """Business-rule violation; `status` maps to an HTTP status in the API layer."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status
