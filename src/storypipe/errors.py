class StoryPipeError(Exception):
    """Structured, fail-closed error. code is stable and machine-readable."""

    def __init__(self, code: str, message: str, *, stage: str = "", details=None, retryable: bool = False):
        super().__init__(f"[{code}] {message}")
        self.code, self.message, self.stage = code, message, stage
        self.details = details or []
        self.retryable = retryable

    def as_dict(self):
        return {"status": "error", "code": self.code, "stage": self.stage, "message": self.message,
                "details": self.details, "retryable": self.retryable}
