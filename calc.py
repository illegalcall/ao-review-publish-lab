def average(values):
    """Return the mean of a non-empty list of numbers."""
    return sum(values) / len(values)


def clamp(value, low, high):
    """Return value limited to the range [low, high]."""
    return max(low, min(value, low))
