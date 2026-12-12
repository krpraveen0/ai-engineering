"""Trace byte segmentation, ranked merges and two recoverable failures."""

import argparse
import json
from pathlib import Path

from bpe_lab import ByteBPE
from bpe_lab.model_io import dumps, loads


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("text", nargs="?", default="कृपया भुगतान करें 👩🏽‍💻")
    parser.add_argument("--drills", action="store_true")
    args = parser.parse_args()

    corpus = Path(__file__).resolve().parent / "data" / "synthetic_corpus.txt"
    model = ByteBPE.train(corpus.read_text(encoding="utf-8").splitlines(), 64)
    ids = model.encode(args.text)
    recovered = model.decode(ids)
    assert recovered == args.text
    print("input:", repr(args.text))
    print("UTF-8:", args.text.encode("utf-8").hex(" "))
    print("ids:", ids)
    print("token byte slices:", [model.tokens[token_id].hex(" ") for token_id in ids])
    print("recovered:", repr(recovered))

    if args.drills:
        from unicodedata import normalize

        original = "cafe\u0301"
        normalized = normalize("NFC", original)
        print("NFD/NFC byte lengths:", len(original.encode()), len(normalized.encode()))
        assert model.decode(model.encode(original)) == original
        assert model.decode(model.encode(normalized)) != original
        corrupt = json.loads(dumps(model))
        corrupt["tokens"][1]["id"] = 0
        try:
            loads(json.dumps(corrupt).encode())
        except ValueError as exc:
            print("corrupt model rejected:", exc)
        else:
            raise AssertionError("corrupt model was accepted")
        assert model.decode(ids) == recovered
        try:
            model.decode([255])
        except UnicodeDecodeError:
            print("invalid UTF-8 rejected; current model still serves the original input")
        else:
            raise AssertionError("invalid UTF-8 was accepted")


if __name__ == "__main__":
    main()
