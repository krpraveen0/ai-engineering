"""Canonical model JSON and validation before a tokenizer can be activated."""

import base64
import binascii
import json
from pathlib import Path

from .bpe import ByteBPE
from .byte_tokenizer import BASE, MAX_MERGES

MAX_MODEL_BYTES = 1_048_576


def _encode_token(token: bytes) -> str:
    return base64.b64encode(token).decode("ascii")


def dumps(model: ByteBPE) -> bytes:
    payload = {
        "version": 1,
        "tokens": [
            {"id": token_id, "bytes": _encode_token(token)}
            for token_id, token in enumerate(model.tokens)
        ],
        "merges": [
            {"rank": rank, "pair": list(pair)}
            for rank, pair in enumerate(model.merges)
        ],
    }
    return (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate model JSON key")
        result[key] = value
    return result


def _has_fields(record: object, *fields: str) -> bool:
    return isinstance(record, dict) and record.keys() == set(fields)


def _is_index(value: object, expected: int) -> bool:
    return type(value) is int and value == expected


def loads(raw: bytes) -> ByteBPE:
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("model byte limit exceeded")
    try:
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("invalid model JSON") from exc
    if not _has_fields(payload, "version", "tokens", "merges") or not _is_index(payload["version"], 1):
        raise ValueError("unsupported model schema or version")

    tokens, merges = payload["tokens"], payload["merges"]
    if not isinstance(tokens, list) or not isinstance(merges, list) or len(merges) > MAX_MERGES:
        raise ValueError("invalid model tables")
    if len(tokens) != len(BASE) + len(merges):
        raise ValueError("invalid base-byte coverage or merge count")

    decoded = []
    for token_id, row in enumerate(tokens):
        if not _has_fields(row, "id", "bytes") or not _is_index(row["id"], token_id):
            raise ValueError("token IDs must be unique and contiguous")
        try:
            if not isinstance(row["bytes"], str):
                raise ValueError("invalid token encoding")
            token = base64.b64decode(row["bytes"], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("invalid token base64") from exc
        if _encode_token(token) != row["bytes"]:
            raise ValueError("token base64 must be canonical")
        decoded.append(token)

    pairs = []
    for rank, row in enumerate(merges):
        if not _has_fields(row, "rank", "pair") or not _is_index(row["rank"], rank):
            raise ValueError("merge ranks must be unique and contiguous")
        if not isinstance(row["pair"], list) or len(row["pair"]) != 2:
            raise ValueError("invalid merge pair")
        pairs.append(tuple(row["pair"]))

    model = ByteBPE(pairs)
    if tuple(decoded) != model.tokens:
        raise ValueError("token bytes differ from base coverage or merge definitions")
    return model


def load(path: Path) -> ByteBPE:
    with path.open("rb") as source:
        return loads(source.read(MAX_MODEL_BYTES + 1))
