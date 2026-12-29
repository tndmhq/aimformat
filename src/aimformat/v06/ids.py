"""Deterministic ids for a source document imported in final document order."""

from collections.abc import Iterable, Iterator
from hashlib import sha256
from itertools import count
from string import ascii_lowercase, digits

ALPHABET = ascii_lowercase + digits


def import_ids(source: bytes, taken: Iterable[str] = ()) -> Iterator[str]:
    """Yield new ids, advancing the source index for every collision."""
    digest = sha256(source).hexdigest()
    used = set(taken)
    for index in count(1):
        value = sha256(f"{digest} {index}".encode("ascii")).digest()
        name = ascii_lowercase[value[0] % 26] + "".join(ALPHABET[b % 36] for b in value[1:4])
        if name not in used:
            used.add(name)
            yield name
