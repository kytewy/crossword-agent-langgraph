# The Journey: Building a Crossword Agent by Measurement

This is the experiment log for this repository — what was tried, what the numbers said, what was
kept, and what was reverted. Final state: **0.939 mean exact-match, 13–16 of 40 puzzles fully
solved**, at ≤3 LLM calls per puzzle. The more useful story is how it got there: of seven
substantive changes attempted, **three were reverted on measurement, one was killed before any
API spend, and one — the biggest win — was found by noticing a number that refused to move.**

---

## 1 · Read the data before designing anything

Three facts about the 40-puzzle corpus shaped every later decision:

- **Every grid ships pre-solved.** Passing `puzzle.grid` to the solver hands it the answer key.
  The solver therefore receives a masked render (`_` fillable, `.` block), and a unit test asserts
  the masked grid contains no letters at all.
- **Entries carry clue numbers but no coordinates.** The standard crossword numbering rule
  recovers them — verified exactly, **804/804 entries across 40/40 puzzles** — and that
  verification became a regression test.
- **23 puzzles list the same slot twice** with different clue wording. Deduplication merged them
  (804 → 781 entries) and handed the solver both phrasings as extra hints.

One more, discovered later at scoring time: the corpus stores multi-word answers without
separators (`GUINEAPIG`), so scoring normalizes both sides to bare A–Z — a model answering
`GUINEA PIG` is right, and a naive comparison would have scored it wrong.

## 2 · Measure the failures before fixing them

The baseline (one model call per puzzle, gpt-5.4-mini) scored 0.771. Instead of guessing at
improvements, every wrong answer was classified by deterministic code into exactly one bucket:

| Failure mode | Share of 179 errors |
|---|---:|
| Wrong length (`MARTEN` for a 5-letter STOAT) | 78.8% |
| Right length, disagrees with a crossing | 17.9% |
| Plausible, fits, still wrong | 3.4% |

**96.7% of errors broke a rule the grid itself imposes** — detectable without the answer key.
That one table justified the architecture: validation as a trigger for repair.

## 3 · The repair loop — and the bug that almost hid its value

```mermaid
flowchart LR
    solve --> validate
    validate -- "invalid, rounds left" --> repair
    repair --> validate
    validate -- clean or capped --> score
```

Validation checks charset, length, and crossing agreement — never ground truth — so failing
entries can be re-asked without contaminating the eval. The first implementation measured
**+0.000 gain for 6 wasted calls.** A 3-puzzle smoke test showed why: told `JALAPENO` was one
letter too long for CAYENNE's slot, the model returned `JALAPEN` — satisfying the validator by
truncating the word. It was converting detectable errors into undetectable ones.

One added paragraph — *never truncate or pad; a wrong-size synonym means a different word, not a
mangled one* — took the same probe from +0.000 to +0.032, and the full sweep to **0.854
(+0.082), with the first 4 fully-solved puzzles.** The single highest-leverage sentence in the
project.

## 4 · The graveyard: three plausible ideas, tested and reverted

Each of these sounded right. Each was measured. None survived.

| Idea | Result | Why it failed |
|---|---|---|
| Re-open a failure's **crossing entries** too | 0.798 (vs 0.854) | Re-asking about validated answers broke 48 while fixing 66; round 2 was net negative |
| Show repair the **board so far** (grid with working answers filled in) | 0.808 | Strictly more information, much less *pointed* — the per-entry pattern line it replaced carried the gain |
| **Worked example** in the solver prompt | pre-repair unchanged at 0.772 | The model didn't need the task explained; capability was the ceiling |

A pattern emerged: **instructions and extra context kept measuring flat-to-negative; only
mechanisms moved the number.** The reverts are ordinary commits — the history is the lab
notebook.

Along the way the measurement caught a real bug: the crossing-letter hint was built from a cell
map the failing entry itself had voted on, so `BAT` (wrong) crossing `COW` (right) produced the
hint `_ A T` — **echoing the wrong answer back as established fact** while hiding the crosser's
`C`. The fix (patterns come only from entries that *passed* validation) outlived the experiment
that exposed it.

## 5 · The noise band that changed the rules

Re-running the *identical* configuration produced 0.854, then 0.876. From then on, **no change
was judged on a single sweep**: two runs per configuration, compared on means, wins declared only
beyond the ±0.02 band. This immediately reclassified one earlier "improvement" as noise — and
later stopped a promising-looking lexicon result from being oversold.

## 6 · The rebuild that was killed for zero dollars

The tempting next architecture: constraint-first solving — the model only ever *chooses* from
dictionary candidates filtered by length and crossing letters, making wrong-length and non-word
answers impossible by construction (the Dr.Fill shape). Before building it, a measurement script
(`scripts/check_lexicon.py`) asked two questions:

- **Can the dictionary even express the answers?** No — web2 covers **82.4%** of ground-truth
  answers. It has no plurals (`CLAMS`), no modern vocabulary (`SNOWBOARDING`, `SCUBA`), no
  loanwords (`TACO`, `AIOLI`), no multi-word fills (`GUINEAPIG`), no abbreviations (`DNA`). A
  hard constraint caps accuracy below the existing baseline.
- **Would candidate lists help at real repair states?** Barely — the median pattern-filtered list
  held **1,394 words**, and a top-15 sample contained the true answer **16%** of the time.
  Mostly-wrong lists are distractors, not hints.

The rebuild was never built. What shipped instead was what the data supported: an **advisory**
note when a failed answer isn't a dictionary word (the `OREGA`/`JALAPEO` class — the model had
learned to truncate to the *correct* length, defeating the length check), and the complete
candidate list only when the pattern narrows it to ≤40 words. Two-sweep verdict: **0.867 mean vs
0.867 baseline — within noise on the headline**, kept anyway because every mechanism metric
improved at zero marginal cost: invented non-words 30/40 → 27/22 per run, repair fixed:broken
2.8:1 → 4.6:1, and 86% of offered candidates adopted.

## 7 · The number that refused to move

Across six prompt and structure configurations, **pre-repair exact-match never left ~0.775**:

```
baseline A            0.772
baseline B            0.778
+ worked example      0.772
+ filled grid         0.772
lexicon run 1         0.784
lexicon run 2         0.775
```

Initial solve quality was a pure function of the model — a capability ceiling no scaffolding
touched. That diagnosis made the next experiment obvious and cheap (`--model` is a flag):

| model | sweeps | mean | solved | pre-repair |
|---|---|---:|---:|---:|
| gpt-5.4-mini | 0.867 · 0.867 | 0.867 | 5–6 /40 | ~0.775 |
| **gpt-5.4** | 0.942 · 0.936 | **0.939** | **13–16 /40** | **~0.90** |

+0.072 — 3.5× the noise band, the only change in the project to clear the protocol. And the
scaffolding transfers: on the stronger model the repair loop's value shifts from salvaging
entries to **finishing puzzles** (3–6 solved pre-repair → 13–16 after), at fewer repair calls.
Token counts per sweep are nearly identical (~130k in / ~16k out), so the cost delta is purely
the per-token price gap — recorded in every report so the trade is explicit.

## 8 · What I'd do next

In order of expected value per unit effort:

1. **Arbitrate crossing conflicts.** Half the remaining errors are two plausible answers fighting
   over a cell. A targeted "here are both candidates and both clues — which letter is right?"
   call attacks the dominant surviving mode.
2. **A crossword-specific word list** as a second lexicon tier (`Lexicon(extra_words=...)`), which
   the coverage gate showed is the binding constraint — closing the 17.6% gap would make candidate
   lists trustworthy enough to widen.
3. **Screen cheap, confirm expensive.** Use `gpt-5.4-nano` sweeps for iteration and the two-run
   full-model protocol only for candidate changes — the harness already supports it.
4. **Eval in CI.** A `--limit` sweep on a pinned seed corpus as a regression gate, so a prompt
   edit that reintroduces truncation is caught by the pipeline, not by a person reading reports.
5. **A second corpus source.** All 40 puzzles come from one generator (all 15×15, one clue
   style). The eval's slices (theme × difficulty) are honest, but generalization claims need
   grids this generator didn't make.

---

*Every number above is reproducible from the committed harness: `uv run python
scripts/run_eval.py` writes the same report format these tables quote, and
`scripts/check_lexicon.py` regenerates the coverage figures.*
