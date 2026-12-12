_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value):
    """Neutralise spreadsheet formula injection in untrusted string cells."""
    if isinstance(value, str) and value.startswith(_TRIGGERS):
        return "'" + value
    return value
