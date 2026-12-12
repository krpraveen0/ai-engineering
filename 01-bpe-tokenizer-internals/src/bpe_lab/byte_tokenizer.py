"""Strict UTF-8 byte baseline and shared input bounds."""

from collections.abc import Iterable
from itertools import islice

BASE = tuple(bytes((value,)) for value in range(256))
MAX_INPUT_BYTES = 65_536
MAX_CORPUS_BYTES = 262_144
MAX_DOCUMENTS = 4_096
MAX_MERGES = 512


def utf8(text: str) -> bytes:
    if not isinstance(text, str):
        raise TypeError("expected a Unicode string")
    if len(text) > MAX_INPUT_BYTES:
        raise ValueError("input exceeds UTF-8 byte limit")
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_INPUT_BYTES:
        raise ValueError("input exceeds UTF-8 byte limit")
    return encoded


def decode_tokens(token_ids: Iterable[int], vocabulary: tuple[bytes, ...]) -> str:
    output = bytearray()
    for token_id in islice(token_ids, MAX_INPUT_BYTES + 1):
        if type(token_id) is not int or not 0 <= token_id < len(vocabulary):
            raise ValueError("invalid token ID")
        token = vocabulary[token_id]
        if len(output) + len(token) > MAX_INPUT_BYTES:
            raise ValueError("decoded text exceeds UTF-8 byte limit")
        output.extend(token)
    return output.decode("utf-8", errors="strict")


class ByteTokenizer:
    def encode(self, text: str) -> list[int]:
        return list(utf8(text))

    def decode(self, token_ids: Iterable[int]) -> str:
        return decode_tokens(token_ids, BASE)
