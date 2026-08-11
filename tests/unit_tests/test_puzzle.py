import re

import pytest

from agent.domain.puzzle import (
    Puzzle,
    list_puzzle_ids,
    load_puzzle,
    parse_puzzle,
    render_masked_grid,
    render_prompt,
)

ALL_IDS = list_puzzle_ids()


def test_corpus_is_present():
    assert len(ALL_IDS) > 0, "no puzzles found -- is data/raw populated?"


@pytest.mark.parametrize("puzzle_id", ALL_IDS)
def test_derived_positions_match_declared_answers(puzzle_id):
    """The numbering algorithm must reproduce every declared answer.

    parse_puzzle raises on any mismatch, so this both freezes the 804/804
    reconstruction and guards against a future parser change silently pairing a
    clue with the wrong grid position.
    """
    puzzle = load_puzzle(puzzle_id)
    assert puzzle.entries, f"{puzzle_id} parsed to zero entries"
    for entry in puzzle.entries:
        assert len(entry.answer) == entry.length


@pytest.mark.parametrize("puzzle_id", ALL_IDS)
def test_masked_grid_leaks_no_letters(puzzle_id):
    """The masked grid must not contain a single answer letter.

    The corpus stores grids pre-solved, so this is the check standing between
    the solver and its own answer key.
    """
    masked = render_masked_grid(load_puzzle(puzzle_id))
    assert not re.search(r"[A-Za-z]", masked), f"{puzzle_id} mask leaked letters"


def test_prompt_leads_with_the_theme():
    """Eval 16: the theme line reaches every call site via render_prompt."""
    prompt = render_prompt(load_puzzle(ALL_IDS[0]))
    assert prompt.splitlines()[0].startswith("Theme: ")


def test_prompt_grid_block_leaks_no_answers():
    """The grid section of the prompt must carry no letters at all.

    Scoped to the grid block on purpose. Checking the whole prompt would flag
    false positives: clue text legitimately contains other entries' answers, as
    in easy__food__021 where "stew of meat and vegetables..." contains the
    answer VEGETABLE belonging to a different clue.
    """
    for puzzle_id in ALL_IDS:
        prompt = render_prompt(load_puzzle(puzzle_id))
        grid_block = prompt.split("ACROSS")[0].split(":\n", 1)[1]
        assert not re.search(r"[A-Za-z]", grid_block), f"{puzzle_id} grid block leaked letters"


def test_clue_text_never_contains_its_own_answer():
    """A clue that spells out its own answer would make the eval meaningless."""
    offenders = []
    for puzzle_id in ALL_IDS:
        for entry in load_puzzle(puzzle_id).entries:
            collapsed = re.sub(r"[^A-Z]", "", entry.clue.upper())
            if entry.answer in collapsed:
                offenders.append(f"{puzzle_id}:{entry.key} {entry.answer}")
    assert not offenders, f"clues giving away their own answer: {offenders}"


def test_entry_keys_are_unique_and_well_formed():
    puzzle = load_puzzle(ALL_IDS[0])
    keys = [e.key for e in puzzle.entries]
    assert len(keys) == len(set(keys))
    assert all(re.fullmatch(r"[AD]\d+", k) for k in keys)


def test_parse_puzzle_raises_on_grid_answer_mismatch():
    """A clue whose answer disagrees with the grid must fail loudly."""
    raw = {
        "id": "broken",
        "data": {
            "size": 3,
            "theme": "t",
            "difficulty": "easy",
            "grid": [["C", "A", "T"], [None, None, None], [None, None, None]],
            "across": [{"number": 1, "clue": "feline", "answer": "DOG", "length": 3}],
            "down": [],
        },
    }
    with pytest.raises(ValueError, match="grid spells"):
        parse_puzzle(raw)


def test_parse_puzzle_handles_a_minimal_grid():
    raw = {
        "id": "tiny",
        "interlock_density": 0.5,
        "data": {
            "size": 3,
            "theme": "animals",
            "difficulty": "easy",
            "grid": [["C", "A", "T"], ["O", None, None], ["W", None, None]],
            "across": [{"number": 1, "clue": "feline", "answer": "CAT", "length": 3}],
            "down": [{"number": 1, "clue": "bovine", "answer": "COW", "length": 3}],
        },
    }
    puzzle = parse_puzzle(raw)
    assert isinstance(puzzle, Puzzle)
    assert {e.key for e in puzzle.entries} == {"A1", "D1"}
    assert puzzle.entry("A1").row == 0 and puzzle.entry("A1").col == 0
    assert render_masked_grid(puzzle).splitlines()[0] == "_ _ _"
