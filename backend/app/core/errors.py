class NotFound(ValueError, LookupError):
    """Missing, or owned by someone else. Callers cannot tell which; the API returns 404."""
