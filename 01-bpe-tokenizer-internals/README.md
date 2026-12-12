# Module 01 — BPE Tokenizer Internals

Train a byte-level BPE tokenizer from scratch, prove exact round trips, and compare
the resulting token counts with a raw UTF-8 byte baseline and OpenAI's
`tiktoken` 0.14.0 using `o200k_base`.

## Run the lab

Use Python 3.12 or newer. From this folder, create an isolated environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[lab]'
python -m pytest -q
python demo.py --drills
python benchmark.py --output results/local-benchmark.json
```

In Windows PowerShell, create it with `py -3.12 -m venv .venv` and activate it with
`.venv\Scripts\Activate.ps1`. The install uses `python -m pip install -e ".[lab]"`
and the three verification commands are the same. First setup may download
dependencies and the reference vocabulary. The benchmark reads the upstream rank
file to verify its digest and measure its serialized size. The tokenizer core and
demo use the Python standard library.

## Follow the code

| File | What to inspect |
| --- | --- |
| [byte_tokenizer.py](src/bpe_lab/byte_tokenizer.py) | Byte IDs 0–255, input bounds, and strict decode |
| [bpe.py](src/bpe_lab/bpe.py) | Pair counts, byte-order tie-break, learned ranks, and left-to-right replacement |
| [model_io.py](src/bpe_lab/model_io.py) | Canonical serialization and validation of schema, vocabulary, and merge order |
| [benchmark.py](benchmark.py) | Split integrity, public tiktoken API, timed operations, traced allocations, and acceptance gates |
| [tests](tests) | Multilingual, normalization, seeded Unicode, model corruption, and limit assertions |

Training sees only [the synthetic training corpus](data/synthetic_corpus.txt).
[Held-out examples](data/heldout.json) cover English, Hindi, Telugu, combining
marks, emoji, code, JSON, and unseen strings. Document boundaries inhibit merges
across examples. Within an example, this implementation permits merges across
whitespace and Unicode scalar boundaries. Decode joins the token bytes before
validating UTF-8.

The trainer counts adjacent pairs and chooses the most frequent eligible pair.
Equal counts resolve by lexicographic order of the pair's two byte strings. A
pair is eligible when it appears at least twice and its concatenated byte string
is absent from the vocabulary. Runtime encoding selects the lowest available
rank and replaces non-overlapping occurrences. The model JSON stores the exact
merge history, which the loader replays before accepting the token table.

## Recorded sandbox run

| Measure | B0 raw bytes | T1 64-merge lab | C1 o200k_base |
| --- | ---: | ---: | ---: |
| Exact round trips | 14/14 | 14/14 | 14/14 |
| Errors or unknowns | 0 | 0 | 0 |
| Held-out tokens | 724 | 420 | 170 |
| Input bytes per token | 1.000 | 1.724 | 4.259 |
| Median encode, µs | 0.381 | 60.019 | 2.163 |
| p95 encode, µs | 0.531 | 165.134 | 4.707 |
| Median decode, µs | 5.358 | 3.996 | 0.671 |
| p95 decode, µs | 9.965 | 6.189 | 0.881 |
| Peak traced encode allocation, bytes | 1,067 | 1,592 | 696 |
| Peak traced decode allocation, bytes | 597 | 609 | 572 |
| Serialized vocabulary artifact, bytes | 256 | 10,164 | 3,613,922 |

T1 cut token count by 42.0% against B0. All four gates and all 42 tests passed.
There were 10 warm-ups and 1,200 timings per operation per implementation.
For C1, the size is the upstream rank file. B0 materializes the implicit byte
table and T1 serializes the token and merge tables in JSON. Allocation measures
trace Python allocations per operation after constructing the tokenizer. Native
allocations, process RSS, and loaded tokenizer residency fall outside that
measurement. The reference uses a different corpus, vocabulary, pre-tokenizer,
and native implementation. Timings apply to this sandbox and sample mix.

[Benchmark JSON](results/benchmark.json) includes per-category token counts,
data hashes, and the merge-budget sweep. [Benchmark stdout](results/benchmark-stdout.txt),
[test stdout](results/test-output.txt), [failure drill stdout](results/demo-output.txt),
and [environment](results/environment.txt) let you audit the run.

## Practice

1. Run `python demo.py --drills`. Explain why decoding a single token's bytes can
   raise an error even when the complete sequence round-trips exactly.
2. In the benchmark, compare Hindi/Telugu results with the unseen cases. Point to
   a category where byte coverage guaranteed reversibility and offered little
   reduction at the chosen merge budget.
3. Extend the encoder with half-open UTF-8 byte spans per token by cumulatively
   adding `len(model.tokens[token_id])`. Test that each slice equals its token
   bytes and the spans partition the original UTF-8 sequence, including emoji.
   Track grapheme boundaries separately if spans are shown in a UI.

[Notion deep dive and visual walkthrough](https://app.notion.com/p/434c633ae23a818094dbd1e6f508b37b)
