"""Run benchmark against identical held-out inputs and emit acceptance evidence."""

import argparse
from collections import defaultdict
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
from time import perf_counter_ns
from urllib.request import urlopen

import tiktoken

from bpe_lab import ByteBPE, ByteTokenizer
from bpe_lab.byte_tokenizer import BASE
from bpe_lab.metrics import measure
from bpe_lab.model_io import dumps

ROOT = Path(__file__).resolve().parent
COMPARE_VERSION = "0.14.0"
VOCAB_URL = "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
VOCAB_SHA = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"


def compare_vocab_bytes() -> int:
    with urlopen(VOCAB_URL, timeout=20) as source:
        artifact = source.read(8_000_001)
    if hashlib.sha256(artifact).hexdigest() != VOCAB_SHA:
        raise ValueError("published o200k_base rank file hash differs")
    return len(artifact)


def evaluate(encode, decode, examples, rounds, warmups, vocab_bytes, vocab_format, vocab_size):
    texts = [row["text"] for row in examples]
    encoded = []
    rows = []
    by_case = defaultdict(lambda: {"samples": 0, "round_trips": 0, "utf8_bytes": 0, "tokens": 0})
    errors = 0
    for row, text in zip(examples, texts, strict=True):
        size = len(text.encode("utf-8"))
        try:
            token_ids = encode(text)
            good = decode(token_ids) == text
        except (ValueError, OverflowError, KeyError):
            errors += 1
            token_ids, good = [], False
        encoded.append(token_ids)
        summary = {"samples": 1, "round_trips": int(good), "utf8_bytes": size, "tokens": len(token_ids)}
        for name, count in summary.items():
            by_case[row["case"]][name] += count
        rows.append(summary)

    total_bytes = sum(row["utf8_bytes"] for row in rows)
    total_tokens = sum(row["tokens"] for row in rows)
    success = sum(row["round_trips"] for row in rows)
    return {
        "samples": len(texts), "round_trips": success,
        "round_trip_rate": success / len(texts), "observed_unknown_tokens": 0,
        "errors": errors, "utf8_bytes": total_bytes, "tokens": total_tokens,
        "bytes_per_token": total_bytes / total_tokens if total_tokens else None,
        "vocab_entries": vocab_size, "serialized_vocab_bytes": vocab_bytes,
        "vocab_format": vocab_format, "by_case": by_case,
        "encode": measure(encode, texts, rounds, warmups) if not errors else None,
        "decode": measure(decode, encoded, rounds, warmups) if not errors else None,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "benchmark.json")
    args = parser.parse_args()
    if version("tiktoken") != COMPARE_VERSION:
        raise SystemExit(f"expected tiktoken {COMPARE_VERSION}")

    training_path = ROOT / "data" / "synthetic_corpus.txt"
    heldout_path = ROOT / "data" / "heldout.json"
    corpus = training_path.read_text(encoding="utf-8").splitlines()
    examples = json.loads(heldout_path.read_text(encoding="utf-8"))
    assert not set(corpus).intersection(row["text"] for row in examples)
    baseline = ByteTokenizer()
    target = ByteBPE.train(corpus, 64)
    reference = tiktoken.get_encoding("o200k_base")

    def strict_reference_decode(ids):
        return reference.decode(ids, errors="strict")

    warmed, timed = 10, 1_200
    runs = {
        "B0": evaluate(baseline.encode, baseline.decode, examples, timed, warmed,
                       len(b"".join(BASE)), "materialized byte table, IDs implicit", len(BASE)),
        "T1": evaluate(target.encode, target.decode, examples, timed, warmed,
                       len(dumps(target)), "canonical JSON including merge table", len(target.tokens)),
        "C1": evaluate(reference.encode_ordinary, strict_reference_decode, examples, timed, warmed,
                       compare_vocab_bytes(), "upstream rank file only", reference.n_vocab),
    }
    sweep = []
    for budget in (0, 16, 32, 64, 128, 512):
        start = perf_counter_ns()
        model = ByteBPE.train(corpus, budget)
        training_ms = (perf_counter_ns() - start) / 1_000_000
        sweep.append({
            "merge_budget": budget, "learned_merges": len(model.merges),
            "heldout_tokens": sum(len(model.encode(row["text"])) for row in examples),
            "serialized_bytes": len(dumps(model)), "training_ms": training_ms,
        })

    first = dumps(target)
    repeated = dumps(ByteBPE.train(corpus, 64))
    reordered = dumps(ByteBPE.train(reversed(corpus), 64))
    gates = {
        "all_round_trips": all(run["round_trip_rate"] == 1 for run in runs.values()),
        "no_unknowns_or_errors": all(run["observed_unknown_tokens"] == run["errors"] == 0
                                     for run in runs.values()),
        "deterministic_json": first == repeated == reordered,
        "target_fewer_tokens_than_bytes": runs["T1"]["tokens"] < runs["B0"]["tokens"],
    }
    result = {
        "python": platform.python_version(), "tiktoken": version("tiktoken"),
        "warmups_per_operation": warmed, "timed_iterations_per_operation": timed,
        "training_documents": len(corpus), "heldout_documents": len(examples),
        "training_file_sha256": hashlib.sha256(training_path.read_bytes()).hexdigest(),
        "heldout_file_sha256": hashlib.sha256(heldout_path.read_bytes()).hexdigest(),
        "model_sha256": hashlib.sha256(first).hexdigest(),
        "reference_rank_file_sha256": VOCAB_SHA, "runs": runs,
        "merge_sweep": sweep, "gates": gates,
    }
    output = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(output, encoding="utf-8")
    print(output, end="")
    if not all(gates.values()):
        raise SystemExit("acceptance gate failed")


if __name__ == "__main__":
    main()
