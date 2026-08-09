import pytest

from agent.lexicon import get_lexicon
from agent.puzzle import parse_puzzle
from agent.solve import (
    CANDIDATE_LIST_CAP,
    REPAIR_PROMPT,
    build_repair_messages,
    candidate_offers,
)
from agent.validate import cells_for, validate, working_letters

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


# --- repair prompt ----------------------------------------------------------


def _repair_body(preds):
    puzzle = tiny()
    result = validate(puzzle, preds)
    letters = working_letters(puzzle, preds, result)
    return build_repair_messages(puzzle, result.invalid, letters)[-1]["content"]


def test_nonword_note_appears_for_invented_answers():
    """XVQ conflicts with COW at (0,0), so it reaches repair -- with the note.

    (A non-word that happens to agree at its crossings never fails validation
    and so never reaches repair at all -- a known, deliberate limit of keeping
    `is_word` out of `validate()`.)
    """
    body = _repair_body({"A1": "XVQ", "D1": "COW"})
    assert "note: XVQ is not in the English dictionary" in body
    # COW is flagged too (other side of the conflict) but is a real word.
    assert "note: COW is not" not in body


def test_no_nonword_note_for_real_words():
    """SPINACH-for-LETTUCE failures are real words; the note must stay silent."""
    body = _repair_body({"A1": "BAT", "D1": "COW"})
    assert "not in the English dictionary" not in body.split("Fix these")[1]


def test_candidates_shown_only_when_list_is_small():
    puzzle = tiny()
    result = validate(puzzle, {"A1": "CATS", "D1": "COW"})
    letters = working_letters(puzzle, {"A1": "CATS", "D1": "COW"}, result)
    offers = candidate_offers(puzzle, result.invalid, letters)
    lex = get_lexicon()
    full = lex.candidates(3, "C..")
    if len(full) <= CANDIDATE_LIST_CAP:
        assert offers.get("A1") == full
    else:
        assert "A1" not in offers


def test_offered_lists_are_complete_not_samples():
    """An offer must be the whole filtered set -- a sample presented as the
    universe is how the top-15 design failed the coverage gate."""
    puzzle = tiny()
    result = validate(puzzle, {"A1": "CATS", "D1": "COW"})
    letters = working_letters(puzzle, {"A1": "CATS", "D1": "COW"}, result)
    for key, shown in candidate_offers(puzzle, result.invalid, letters).items():
        entry = puzzle.entry(key)
        pattern = "".join(letters.get(c, ".") for c in cells_for(entry))
        assert shown == get_lexicon().candidates(entry.length, pattern)


def test_anti_truncation_instruction_survives():
    """Load-bearing: the one prompt change with measured evidence behind it."""
    assert "JALAPEN is not a word" in REPAIR_PROMPT
    assert "Truncating or padding" in REPAIR_PROMPT


def test_candidate_advisory_escape_present():
    """Candidates are advisory; the model must keep an exit."""
    assert "answer\nwith the correct word anyway" in REPAIR_PROMPT or (
        "answer" in REPAIR_PROMPT and "correct word anyway" in REPAIR_PROMPT
    )
