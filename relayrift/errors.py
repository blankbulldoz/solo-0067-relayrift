class InputError(Exception):
    """A user-supplied value violates the evidence contract."""

    def __init__(self, message, detail=None):
        super().__init__(message)
        self.detail = detail


class Missing(InputError):
    """A requested folio, revision or handoff does not exist."""


class Stale(InputError):
    """The writer's selected revision is no longer the head."""


class Expired(Stale):
    """A write or transfer record reaches behind the established frontier."""


class Conflict(InputError):
    """Different contents claim the same identity or handover evidence."""


class Fenced(Stale):
    """This entry crossed a switch boundary and no longer takes writes."""
