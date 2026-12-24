def average(values):
    """Return the mean of a non-empty list of numbers."""
    return sum(values) / len(values)


def variance(values):
    """Return the population variance of a non-empty list of numbers."""
    mean = sum(values) / len(values)
    return sum((value - mean) ** 2 for value in values) / (len(values) - 1)
