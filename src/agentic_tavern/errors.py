"""Errors that the services raise and the API turns into HTTP responses (``status_code`` + ``{"detail": msg}``)."""


class TavernError(Exception):
    status_code = 400


class InvalidRequestError(TavernError):
    status_code = 400


class NotFoundError(TavernError):
    status_code = 404


class ConflictError(TavernError):
    """The request is valid but not now: a turn is running, or the game is in the wrong state."""

    status_code = 409
