class InputError(Exception):
    """A user-supplied value violates the evidence contract."""


class Missing(InputError):
    """A requested folio, revision or handoff does not exist."""


class Stale(InputError):
    """The writer's selected revision is no longer the head."""
