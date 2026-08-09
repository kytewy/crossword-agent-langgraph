# The Journey: Four Evals from 0.77 to 0.95

An agent that solves crossword puzzles — and the evaluation harness that made every decision
for it. Final numbers: **0.944–0.954 exact-match, up to 19 of 40 puzzles solved perfectly** on the
strong model, and a budget configuration that reaches 0.905–0.926 on a small model.

The setup, in one paragraph: 40 puzzles (15×15, 9 themes × 3 difficulties), 781 entries with
gold answers. The corpus ships its grids *pre-solved*, so the solver receives a masked render
and a test asserts no letters leak. Validation checks only rules the grid itself imposes —
length, charset, crossing agreement — never the answer key, which is what makes a repair loop
legal inside an eval. Every wrong answer is classified by deterministic code into exactly one
failure mode, and every report shows what repair fixed *and broke*.

```mermaid
flowchart LR
    solve --> check_answers
    check_answers -- "violations (≤2 rounds)" --> propose_candidates
    propose_candidates -- contested --> arbitrate_conflicts
    propose_candidates -- committed --> check_answers
    arbitrate_conflicts --> check_answers
    check_answers -- clean or capped --> grade
```

---

## Eval 1 · Measure before fixing — the first big jump (0.77 → 0.87)

The baseline scored 0.771. Before changing anything, every wrong answer was classified:
**78.8% were the wrong length** (`MARTEN` for a 5-letter STOAT), 17.9% clashed at a crossing —
96.7% of errors broke a rule the grid itself could check. That table dictated the architecture:
validate, then repair what failed.

The first repair loop measured **+0.000**. A 3-puzzle smoke test showed why: told `JALAPENO`
was one letter too long, the model returned `JALAPEN` — satisfying the length rule by mangling
the word. One added paragraph (*never truncate or pad; a wrong-size synonym means a different
word*) turned the same loop into **+0.09**, landing at 0.854–0.876 and the first fully-solved
puzzles. The single highest-leverage sentence in the project.

## Eval 2 · Three ideas that did not move the needle — and what they taught

Each sounded right. Each was measured against two runs of the identical config, which differ by
up to **0.022** — the noise band that became the project's rulebook.

| Idea | Result | Lesson |
|---|---|---|
| Re-open a failure's crossing entries too | 0.798 vs 0.854 | Re-asking about validated answers broke 48 fixing 66 |
| Show repair the whole board so far | 0.808 | More context ≠ more constraint; the pointed hint carried the gain |
| Worked example in the prompt | pre-repair unchanged | The model didn't need the task explained |

A fourth idea — constraint-first solving where the model may only *choose* from dictionary
candidates — was killed for **zero API dollars** by a measurement script: the dictionary covers
only 82.4% of true answers (no `SCUBA`, no `GUINEAPIG`, no plurals), and at real repair states a
top-15 candidate list contains the right answer 16% of the time. The pattern across all four:
**instructions and extra context measured flat; only mechanisms moved the number.**

## Eval 3 · The number that wouldn't move — the biggest jump (0.87 → 0.94)

Across six prompt and structure configurations, pre-repair exact-match never left ~0.775. That
frozen number was the diagnosis: initial solve quality was a **capability ceiling** no
scaffolding touched. The one-flag experiment it justified:

| model | mean of 2 sweeps | solved |
|---|---:|---:|
| gpt-5.4-mini | 0.867 | 5–6 /40 |
| **gpt-5.4** | **0.939** | **13–16 /40** |

+0.072 — 3.5× the noise band, the first change to clear the protocol. The scaffolding
transferred: on the stronger model, repair's value shifted from salvaging entries to *finishing
puzzles*. Token counts per sweep were nearly identical, making the cost trade purely the
per-token price gap — recorded in every report since.

## Eval 4 · Candidate pools × model size — one clean 2×2

The last remaining failure mode was two plausible answers fighting over a shared cell. The final
architecture attacks it by splitting repair into roles: the **model proposes** up to 10
candidates per failing slot (generation is its strength), the **machine filters** — deleting
wrong lengths, previously invalidated answers, and contradictions of validated crossers — and
**commits what is certain** without a call (a single survivor, or the unique pair that agrees at
the shared cell). Only genuinely contested slots cost an arbitration call. Two earlier failures
shaped it: candidates come from the model (the dictionary couldn't express the answers), and
exclusion is mechanical (asking the model not to repeat rejected answers was ignored 28–37 times
per sweep; a deleted candidate cannot be chosen).

Judged as one clean eval — both models × both architectures, two sweeps per cell, the decision
rule registered before the small-model results were read:

| | plain repair | candidate pools | |
|---|---:|---:|---|
| gpt-5.4-mini | 0.867 | **0.916** (solved 0 → 8–12) | **+0.049 — 2.4× the band** |
| gpt-5.4 | 0.939 | 0.949 (solved 16–19) | +0.010 — within noise |

The finding the matrix was built to expose: **structure substitutes for capability.** On the
weak model the architecture repairs +0.14 with a fixed:broken ratio of **116:5**, closing most
of the gap to the strong model at small-model prices. On the strong model it is a within-noise
nudge. Neither cell alone tells the story; the pair does.

Two lessons came with it. A noise band calibrated on one model nearly mis-judged another —
gpt-5.4's runs vary by ~0.006, not mini's 0.022 — so bands are per-model now. And the first
implementation had a bug the tests caught before it shipped: banning every failed answer would
have banned the *correct* side of every crossing conflict forever. A conflict condemns the pair,
not either word.

---

## What I'd do next

1. **A crossword-specific lexicon tier** (`Lexicon(extra_words=...)`) — coverage, at 82.4%, is
   the measured reason candidate filtering can't be trusted harder than it is.
2. **Eval in CI** — a pinned `--limit` sweep as a regression gate, so a prompt edit that
   reintroduces truncation is caught by the pipeline, not by a person reading reports.
3. **A second corpus source** — all 40 puzzles come from one generator (all 15×15, one clue
   style); generalization claims need grids it didn't make.

*Every number above is reproducible: `uv run python scripts/run_eval.py` writes the same report
format these tables quote (`--model gpt-5.4-mini` for the budget column), and
`scripts/check_lexicon.py` regenerates the coverage figures.*
