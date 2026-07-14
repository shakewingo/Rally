"""Unit tests for the Qwen-MT translation layer — qwen client faked at the seam."""

from app import qwen, translate


def test_glossary_is_source_target_pairs():
    assert translate.TENNIS_GLOSSARY, "glossary must not be empty"
    for term in translate.TENNIS_GLOSSARY:
        assert set(term) == {"source", "target"}
        assert term["source"] and term["target"]


def test_empty_input_short_circuits(monkeypatch):
    def _boom(text, **kwargs):  # must never be called for empty input
        raise AssertionError("mt_translate should not run on empty input")

    monkeypatch.setattr(qwen, "mt_translate", _boom)
    assert translate.translate_texts([]) == []


def test_happy_path_translates_each_text(monkeypatch):
    monkeypatch.setattr(qwen, "mt_translate", lambda text, **kw: text.replace("hello", "你好"))
    out = translate.translate_texts(["hello a", "hello b"])
    assert out == ["你好 a", "你好 b"]


def test_glossary_is_passed_to_the_client(monkeypatch):
    seen: dict = {}

    def _fake(text, **kwargs):
        seen.update(kwargs)
        return text.upper()

    monkeypatch.setattr(qwen, "mt_translate", _fake)
    translate.translate_texts(["ok"])
    assert seen.get("terms") is translate.TENNIS_GLOSSARY


def test_chunk_split_round_trips(monkeypatch):
    # A single chunk is joined, translated as one string, and split back on the sep.
    calls: list[str] = []

    def _fake(text, **kwargs):
        calls.append(text)
        return text.upper()

    monkeypatch.setattr(qwen, "mt_translate", _fake)
    out = translate.translate_texts(["one", "two", "three"])
    assert out == ["ONE", "TWO", "THREE"]
    # All three fit one chunk → one joined call, not three.
    assert len(calls) == 1


def test_separator_mismatch_falls_back_to_per_text(monkeypatch):
    # A translation that drops the separator must fall back to per-text calls.
    def _fake(text, **kwargs):
        if translate.SEP in text:
            return "collapsed-no-separator"  # broke the round-trip
        return f"[{text}]"

    monkeypatch.setattr(qwen, "mt_translate", _fake)
    out = translate.translate_texts(["a", "b"])
    assert out == ["[a]", "[b]"]


def test_call_failure_returns_original_text(monkeypatch):
    # qwen.mt_translate is contracted to return the original text on failure;
    # that value must survive to the output (no cache-poisoning at the API layer).
    monkeypatch.setattr(qwen, "mt_translate", lambda text, **kw: text)
    out = translate.translate_texts(["untranslatable"])
    assert out == ["untranslatable"]
