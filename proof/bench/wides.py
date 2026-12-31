from __future__ import annotations

import struct

from bench.flags import MASK, signed
from bench.written import WIDEST, Written

LOWEST, HIGHEST, SIGN_BIT = -(1 << 31), 1 << 32, 1 << 31


def _decimals(written: Written, functions: frozenset[str], known: frozenset[str], is_short: bool) -> frozenset[int]:
    texts = (token.text for token in written.tokens_of(functions, known) if token.kind == "number" and "." in token.text)
    given = (float(text.rstrip("fF")) for text in texts if (text[-1] in "fF") == is_short)
    return frozenset(int.from_bytes(struct.pack("<f" if is_short else "<d", value), "little") for value in given)


def wides_in(written: Written, functions: frozenset[str], known: frozenset[str]) -> frozenset[int]:
    whole = {value % WIDEST for value in written.found(functions, known) if not LOWEST <= value < HIGHEST}
    return _decimals(written, functions, known, False) | whole


def words_of_wides(written: Written, functions: frozenset[str], known: frozenset[str]) -> frozenset[int]:
    found = {value >> 32 for value in wides_in(written, functions, known)}
    found |= {bits ^ sign for bits in _decimals(written, functions, known, True) for sign in (0, SIGN_BIT)}
    return frozenset(signed(value + by & MASK) for value in found for by in (-1, 0, 1))
