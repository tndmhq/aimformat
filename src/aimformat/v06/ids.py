"""Deterministic ids for a source document imported in final document order."""

from collections import Counter
from collections.abc import Iterable, Iterator
from hashlib import sha256
from itertools import count
from string import ascii_lowercase, digits

from .registry import REG

ALPHABET = ascii_lowercase + digits


def import_ids(source: bytes, taken: Iterable[str] = ()) -> Iterator[str]:
    """Yield new ids, advancing the source index for every collision."""
    digest = sha256(source).hexdigest()
    used = set(taken) | set(REG["reserved_ids"])
    sizes = Counter(
        len(n)
        for n in used
        if len(n) >= 4 and n[0] in ascii_lowercase and all(c in ALPHABET for c in n)
    )
    length = 4
    for index in count(1):
        while sizes[length] >= 26 * 36 ** (length - 1):
            length += 1
            if length > 64:
                raise ValueError("id space exhausted; create a new document")
        value = sha256(f"{digest} {index}".encode("ascii")).digest()
        for chunk in range(1, (length + 31) // 32):
            value += sha256(f"{digest} {index} {chunk}".encode("ascii")).digest()
        name = ascii_lowercase[value[0] % 26] + "".join(ALPHABET[b % 36] for b in value[1:length])
        if name not in used:
            used.add(name)
            sizes[length] += 1
            yield name
