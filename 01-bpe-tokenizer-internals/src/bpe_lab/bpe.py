"""Deterministic byte-level BPE with an intentionally simple scanning encoder."""

from collections import Counter
from collections.abc import Iterable
from itertools import pairwise
from types import MappingProxyType

from .byte_tokenizer import (
    BASE, MAX_CORPUS_BYTES, MAX_DOCUMENTS, MAX_INPUT_BYTES, MAX_MERGES,
    decode_tokens, utf8,
)

Pair = tuple[int, int]


def replace_pair(ids: list[int], pair: Pair, merged_id: int) -> list[int]:
    result = []
    index = 0
    while index < len(ids):
        if index + 1 < len(ids) and ids[index] == pair[0] and ids[index + 1] == pair[1]:
            result.append(merged_id)
            index += 2
        else:
            result.append(ids[index])
            index += 1
    return result


class ByteBPE:
    def __init__(self, merges: Iterable[Pair] = ()):
        tokens = list(BASE)
        seen_tokens = set(BASE)
        ranks = {}
        for rank, pair in enumerate(merges):
            if rank >= MAX_MERGES:
                raise ValueError("merge limit exceeded")
            token_id = len(tokens)
            if len(pair) != 2 or any(type(part) is not int or not 0 <= part < token_id for part in pair):
                raise ValueError("merge references an unknown or forward token")
            left, right = pair
            if len(tokens[left]) + len(tokens[right]) > MAX_INPUT_BYTES:
                raise ValueError("merged token exceeds UTF-8 byte limit")
            token = tokens[left] + tokens[right]
            if (left, right) in ranks or token in seen_tokens:
                raise ValueError("duplicate merge or token bytes")
            ranks[left, right] = token_id
            tokens.append(token)
            seen_tokens.add(token)
        self._tokens = tuple(tokens)
        self._ranks = MappingProxyType(ranks)

    @property
    def tokens(self) -> tuple[bytes, ...]:
        return self._tokens

    @property
    def merges(self) -> tuple[Pair, ...]:
        return tuple(self._ranks)

    @classmethod
    def train(cls, corpus: Iterable[str], num_merges: int = 64) -> "ByteBPE":
        if type(num_merges) is not int or not 0 <= num_merges <= MAX_MERGES:
            raise ValueError("invalid merge budget")
        documents = []
        total = 0
        for index, text in enumerate(corpus):
            if index >= MAX_DOCUMENTS:
                raise ValueError("corpus document limit exceeded")
            encoded = utf8(text)
            total += len(encoded)
            if total > MAX_CORPUS_BYTES:
                raise ValueError("corpus UTF-8 byte limit exceeded")
            documents.append(list(encoded))

        tokens = list(BASE)
        seen_tokens = set(BASE)
        merges = []
        for _ in range(num_merges):
            counts = Counter(pair for doc in documents for pair in pairwise(doc))
            candidates = (
                (left, right) for (left, right), count in counts.items()
                if count >= 2 and tokens[left] + tokens[right] not in seen_tokens
            )
            pair = min(
                candidates,
                key=lambda item: (-counts[item], tokens[item[0]], tokens[item[1]]),
                default=None,
            )
            if pair is None:
                break
            merged = tokens[pair[0]] + tokens[pair[1]]
            documents = [replace_pair(doc, pair, len(tokens)) for doc in documents]
            merges.append(pair)
            tokens.append(merged)
            seen_tokens.add(merged)
        return cls(merges)

    def encode(self, text: str) -> list[int]:
        ids = list(utf8(text))
        while len(ids) > 1:
            selected = min(
                (pair for pair in pairwise(ids) if pair in self._ranks),
                key=self._ranks.__getitem__,
                default=None,
            )
            if selected is None:
                break
            ids = replace_pair(ids, selected, self._ranks[selected])
        return ids

    def decode(self, token_ids: Iterable[int]) -> str:
        return decode_tokens(token_ids, self._tokens)
