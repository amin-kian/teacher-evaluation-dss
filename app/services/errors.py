class ServiceError(ValueError):
    """Expected validation or business-rule error for a service."""

    def __init__(self, message, *, field=None):
        super().__init__(message)
        self.field = field