def average(values):
    """Return the mean of a non-empty list of numbers."""
    return sum(values) / len(values)


def mode(values):
    """Return the most common value of a non-empty list."""
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return min(counts, key=counts.get)
