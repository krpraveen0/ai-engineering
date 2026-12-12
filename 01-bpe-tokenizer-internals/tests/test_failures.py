import json

import pytest

from bpe_lab import ByteBPE, ByteTokenizer
from bpe_lab.byte_tokenizer import MAX_CORPUS_BYTES, MAX_DOCUMENTS, MAX_INPUT_BYTES, MAX_MERGES
from bpe_lab.model_io import MAX_MODEL_BYTES, dumps, load, loads


@pytest.mark.parametrize("edit", [
    lambda p: p.update(version=2),
    lambda p: p["tokens"].pop(5),
    lambda p: p["tokens"][1].update(id=0),
    lambda p: p["tokens"][1].update(bytes="!"),
    lambda p: p["tokens"][1].update(bytes="AA=="),
    lambda p: p["merges"][0].update(rank=1),
    lambda p: p["merges"][0].update(pair=[256, 98]),
    lambda p: p["merges"][0].update(pair=[True, 98]),
    lambda p: p["merges"][0].update(pair=[97]),
    lambda p: p["merges"][1].update(pair=p["merges"][0]["pair"]),
])
def test_failed_load_cannot_mutate_active_model(edit):
    active = ByteBPE.train(["abbaabba"] * 3)
    original = dumps(active)
    payload = json.loads(original)
    edit(payload)
    with pytest.raises(ValueError):
        loads(json.dumps(payload).encode())
    assert dumps(active) == original


@pytest.mark.parametrize("raw", [b"[]", b"{{", b'{"version":1,"version":1}', b"\xff",
                                 b"[" * 8_000 + b"]" * 8_000])
def test_invalid_json(raw):
    with pytest.raises(ValueError):
        loads(raw)


def test_file_limit_is_enforced_at_read(tmp_path):
    path = tmp_path / "model.json"
    path.write_bytes(b" " * (MAX_MODEL_BYTES + 1))
    with pytest.raises(ValueError, match="model byte limit"):
        load(path)


@pytest.mark.parametrize("tokenizer", [ByteTokenizer(), ByteBPE()])
def test_strict_utf8_and_input_limits(tokenizer):
    with pytest.raises(UnicodeDecodeError):
        tokenizer.decode([255])
    with pytest.raises(UnicodeEncodeError):
        tokenizer.encode("\ud800")
    with pytest.raises(ValueError, match="byte limit"):
        tokenizer.encode("é" * (MAX_INPUT_BYTES // 2 + 1))
    with pytest.raises(ValueError, match="byte limit"):
        tokenizer.decode([65] * (MAX_INPUT_BYTES + 1))
    assert tokenizer.decode(tokenizer.encode("a" * MAX_INPUT_BYTES)) == "a" * MAX_INPUT_BYTES


@pytest.mark.parametrize("ids", [[-1], [256], [True], [1.0]])
def test_invalid_token_ids(ids):
    with pytest.raises(ValueError, match="invalid token ID"):
        ByteBPE().decode(ids)


def test_training_limits():
    with pytest.raises(ValueError, match="merge budget"):
        ByteBPE.train([], MAX_MERGES + 1)
    with pytest.raises(ValueError, match="corpus UTF-8 byte limit"):
        ByteBPE.train(["a" * MAX_INPUT_BYTES] * (MAX_CORPUS_BYTES // MAX_INPUT_BYTES + 1))
    with pytest.raises(ValueError, match="corpus document limit"):
        ByteBPE.train([""] * (MAX_DOCUMENTS + 1))


def test_merged_symbol_growth_has_a_limit():
    merges = [(97, 97)] + [(token, token) for token in range(256, 272)]
    with pytest.raises(ValueError, match="merged token exceeds"):
        ByteBPE(merges)
