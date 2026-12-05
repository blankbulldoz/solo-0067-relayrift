class InputError(Exception):
    """A user-supplied value violates the evidence contract."""


class Missing(InputError):
    """A requested folio, revision or handoff does not exist."""


class Stale(InputError):
    """The writer's selected revision is no longer the head."""


class Rejected(InputError):
    """A received handoff or supplement cannot be admitted to the local archive."""

    def __init__(self, message, reason):
        super().__init__(message)
        self.reason = reason
