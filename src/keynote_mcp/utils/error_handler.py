"""Errors returned by background tools."""


class AppleScriptError(Exception):
    """The document state could not be read."""


class AppleScriptTimeout(AppleScriptError):
    """Timed out reading Keynote state."""


class ParameterError(ValueError):
    """The requested tool or argument is unsupported."""
