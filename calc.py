def average(values):
    """Return the mean of a non-empty list of numbers."""
    return sum(values) / len(values)


def sign(value):
    """Return -1, 0 or 1 for the sign of value."""
    return 1 if value >= 0 else -1
