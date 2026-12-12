from bpe_lab import ByteBPE
from bpe_lab.byte_tokenizer import BASE
from bpe_lab.model_io import dumps, loads


def test_byte_lexicographic_tie_break_and_corpus_order_independence():
    corpus = ["zb zb", "ββ", "ab ab"]
    model = ByteBPE.train(corpus)
    assert model.merges[0] == (97, 98)
    assert dumps(model) == dumps(ByteBPE.train(reversed(corpus)))
    assert loads(dumps(model)).merges == model.merges
    assert model.tokens[:256] == BASE


def test_runtime_uses_rank_and_replaces_nonoverlapping_occurrences():
    model = ByteBPE([(98, 99), (97, 98), (97, 97)])
    assert model.encode("abc") == [97, 256]
    assert model.encode("aaa") == [258, 97]


def test_best_pair_must_repeat_and_cannot_cross_document_boundary():
    assert ByteBPE.train(["ab", "ab"], num_merges=1).merges == ((97, 98),)
    assert ByteBPE.train(["a", "b", "a", "b"]).merges == ()
    assert ByteBPE.train(["ab", "bc"]).merges == ()


def test_same_byte_sequence_cannot_reenter_vocabulary():
    model = ByteBPE.train(["ababc", "abcabc", "zababc"] * 5)
    assert len(set(model.tokens)) == len(model.tokens)
    assert len(model.tokens) == 256 + len(model.merges)


def test_model_file_loads_identically(tmp_path):
    model = ByteBPE.train(["abbaabba", "abbaabba"])
    path = tmp_path / "bpe.json"
    path.write_bytes(dumps(model))
    from bpe_lab.model_io import load
    assert dumps(load(path)) == dumps(model)
