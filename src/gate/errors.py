class GateError(Exception):
    """Base class for errors the CLI reports without a traceback."""


class IntakeError(GateError):
    """The submission folder is missing or malformed."""


class ReviewError(GateError):
    """The requested review action is not allowed."""
