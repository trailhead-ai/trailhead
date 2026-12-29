def initials(name):
    """The first letter of each word of a name."""
    return "".join(word[0].upper() for word in name.split())
