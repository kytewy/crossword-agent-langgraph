import pytest

from agent.lexicon import get_lexicon
from agent.puzzle import parse_puzzle
from agent.validate import validate, working_letters

TINY = {
    "id": "tiny",
    "data": {
        "size": 3,
        "theme": "animals",
        "difficulty": "easy",
        "grid": [["C", "A", "T"], ["O", None, None], ["W", None, None]],
        "across": [{"number": 1, "clue": "feline", "answer": "CAT", "length": 3}],
        "down": [{"number": 1, "clue": "bovine", "answer": "COW", "length": 3}],
    },
}


def tiny():
    return parse_puzzle(TINY)


# --- Lexicon ----------------------------------------------------------------


def test_real_words_are_recognized():
    lex = get_lexicon()
    for word in ("CAT", "THYME", "CAYENNE", "NUTMEG", "HELIX"):
        assert lex.is_word(word), word


def test_invented_words_are_rejected():
    """The OREGA class: right-length strings the model made up under pressure."""
    lex = get_lexicon()
    for word in ("OREGA", "JALAPEO", "CLOVEB", "FLEEQ", "HELZO"):
        assert not lex.is_word(word), word


def test_candidates_respect_length_and_pattern():
    lex = get_lexicon()
    for word in lex.candidates(5, "C...S", limit=25):
        assert len(word) == 5
        assert word[0] == "C" and word[4] == "S"
        assert lex.is_word(word)


def test_candidates_accept_prompt_style_patterns():
    """Spaced `C _ _` patterns from the prompt renderer work directly."""
    lex = get_lexicon()
    assert lex.candidates(3, "C _ _", limit=5) == lex.candidates(3, "C..", limit=5)


def test_candidates_pattern_length_mismatch_raises():
    with pytest.raises(ValueError):
        get_lexicon().candidates(5, "C..S")


def test_candidates_are_frequency_ranked():
    """Common words come first -- CAT should easily beat obscure C_T words."""
    top = get_lexicon().candidates(3, "C.T", limit=3)
    assert "CAT" in top


# --- working_letters (regression: pattern must come from crossers only) -----


def test_working_letters_excludes_failing_entries():
    """A failing entry must not seed its own pattern.

    `result.confirmed` leaks the failing entry's letters wherever they do not
    conflict; a lexicon query filtered by them would search for words that look
    like the wrong answer being replaced.
    """
    puzzle = tiny()
    preds = {"A1": "CATS", "D1": "COW"}
    result = validate(puzzle, preds)
    letters = working_letters(puzzle, preds, result)
    assert letters == {(0, 0): "C", (1, 0): "O", (2, 0): "W"}


def test_working_letters_empty_when_nothing_passes():
    puzzle = tiny()
    preds = {"A1": "BAT", "D1": "DOG"}
    assert working_letters(puzzle, preds, validate(puzzle, preds)) == {}
