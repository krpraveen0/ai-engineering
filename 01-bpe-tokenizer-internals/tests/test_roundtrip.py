import pytest
import tiktoken

from bpe_lab import ByteBPE, ByteTokenizer


@pytest.mark.parametrize("text", [
    "UPI payment received", "नमस्ते, भुगतान करें", "మీ చెల్లింపు అందింది",
    "café", "cafe\u0301", "👩🏽‍💻✅", "", "ᚠᚢ جمعة 🧑🏿‍🚀 𐐷",
    "a\x00\tb\r\n", "a" * 129, "<|endoftext|>",
])
def test_roundtrip(text):
    mature = tiktoken.get_encoding("o200k_base")
    assert mature.decode(mature.encode_ordinary(text), errors="strict") == text
    for tokenizer in (ByteTokenizer(), ByteBPE.train(["café café", "aaaaaa"])):
        assert tokenizer.decode(tokenizer.encode(text)) == text


def test_canonically_equivalent_forms_preserve_identity():
    tokenizer = ByteBPE.train(["café café", "cafe\u0301 cafe\u0301"])
    assert tokenizer.encode("café") != tokenizer.encode("cafe\u0301")
    assert tokenizer.decode(tokenizer.encode("cafe\u0301")) == "cafe\u0301"
