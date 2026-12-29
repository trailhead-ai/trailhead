def one_line(address):
    """An address on one line, without its empty parts."""
    return ", ".join(part.strip() for part in address if part.strip())
