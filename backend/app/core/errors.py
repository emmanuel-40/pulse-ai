class IdempotencyConflict(Exception):
    """Raised when the same idempotency key is reused with a different request."""

    def __init__(self, message: str = "Idempotency key was already used with a different request") -> None:
        self.message = message
        super().__init__(self.message)


class NoteNotFound(Exception):
    """Raised when a requested note does not exist."""

    def __init__(self, message: str = "Note not found") -> None:
        self.message = message
        super().__init__(self.message)


class InvalidStatusTransition(Exception):
    """Raised when a note status change is not allowed."""

    def __init__(self, message: str = "Invalid note status transition") -> None:
        self.message = message
        super().__init__(self.message)
