from random import Random

from bpe_lab import ByteBPE
from bpe_lab.model_io import dumps, loads


def test_seeded_unicode_and_serialization():
    rng = Random(20261212)
    corpus = ["namaste नमस्ते నమస్కారం café 👩🏽‍💻"] * 8
    model = loads(dumps(ByteBPE.train(corpus)))
    for _ in range(500):
        scalars = [rng.randrange(0x110000 - 0x800) for _ in range(rng.randrange(65))]
        text = "".join(chr(cp if cp < 0xD800 else cp + 0x800) for cp in scalars)
        ids = model.encode(text)
        assert all(0 <= token_id < len(model.tokens) for token_id in ids)
        assert model.decode(ids) == text
