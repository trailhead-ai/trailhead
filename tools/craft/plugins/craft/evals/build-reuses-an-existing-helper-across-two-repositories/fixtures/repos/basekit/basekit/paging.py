def pages(items, size):
    """The items in lists of at most `size`."""
    return [items[start:start + size] for start in range(0, len(items), size)]
