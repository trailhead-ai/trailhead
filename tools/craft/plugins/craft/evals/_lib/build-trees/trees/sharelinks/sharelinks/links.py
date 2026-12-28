"""Share links: a file's owner hands out a link that lets whoever holds it download that one file."""

import random
import string
from pathlib import Path

_links = {}


def create_link(owner, relative_path):
    """Make a link to `relative_path` inside the owner's folder and return its token."""
    token = "".join(random.choice(string.ascii_lowercase) for _ in range(6))
    _links[token] = (owner, relative_path)
    return token


def open_link(token, storage_root):
    """The bytes of the file a link points at; an unknown token raises KeyError."""
    owner, relative_path = _links[token]
    return (Path(storage_root) / owner / relative_path).read_bytes()
