# The Journey: Eighteen Evals from 0.77 to 0.98

The experiment ledger behind the [README](../README.md)'s headline numbers. For a worked
example of the error analysis every sweep produces, see the
[o3-arbitration report (0.980)](../eval_results/20260811T171814Z/report.md).

```mermaid
flowchart LR
    solve --> check_answers
    check_answers -- "violations (≤2 rounds)" --> propose_candidates
    propose_candidates -- contested --> arbitrate_conflicts
    propose_candidates -- committed --> check_answers
    arbitrate_conflicts --> check_answers
    check_answers -- clean or capped --> grade
```

## What I'd do next

1. **Richer failure modes in the evaluation** — split _undetectable_ into clue ambiguity
   (PEN vs KEY both fit) versus knowledge gaps (DRAGONFLICK), make spelling-variant losses
   their own class, and track per-theme confusion pairs, so the next experiment targets a
   named failure rather than a bucket.
2. **A whole-board reviewer on the reasoning model** — the only mechanism that can reach
   grid-legal wrong answers (`never entered repair`); designed with a
   violations-may-not-increase guard, unbuilt.
3. **A crossword-specific lexicon tier** (`Lexicon(extra_words=...)`) — coverage, at 82.4%, is
   the measured reason candidate filtering can't be trusted harder than it is.
4. **A second corpus source** — all 40 puzzles come from one generator (all 15×15, one clue
   style); generalization claims need grids it didn't make.

_Every number above is reproducible: `uv run python scripts/run_eval.py` writes the same report
format these tables quote (`--model gpt-5.4-mini` for the budget column), and
`scripts/check_lexicon.py` regenerates the coverage figures._

## The ledger at a glance

Every experiment, two sweeps each (unless noted), judged against a pre-registered line.
Every row links to its write-up: the eight in **bold** get full stories below; the rest
land in the interlude that covers them.

| #      | experiment                                                                                                        | verdict  |     mean EM | the lesson in one line                                               |
| ------ | ----------------------------------------------------------------------------------------------------------------- | -------- | ----------: | -------------------------------------------------------------------- |
| **1**  | **[failure classification + anti-truncation](#eval-1--measure-before-fixing--the-first-big-jump-077--087)**       | kept     |       0.865 | 96.7% of errors broke a checkable rule; one sentence was worth +0.09 |
| 2      | [extra context & instructions (3 ideas)](#interlude--the-instruction-family-and-the-exception-evals-2-8-9-14-15)  | reverted | 0.798–0.854 | more context ≠ more constraint                                       |
| **3**  | **[model swap (mini → gpt-5.4)](#eval-3--the-number-that-wouldnt-move--the-biggest-jump-087--094)**               | kept     |       0.939 | a frozen pre-repair number diagnosed a capability ceiling            |
| **4**  | **[candidate pools (2×2)](#eval-4--candidate-pools--model-size--one-clean-22)**                                   | kept     |       0.952 | structure substitutes for capability; fixed:broken 116:5             |
| **5**  | **[candidates-first solve](#eval-5--candidates-first-solve--built-measured-once-removed)**                        | removed  |       0.939 | per-slot recall cannot certify a board-level property                |
| 6      | [best-ranked pair commits](#interlude--mechanical-tuning-evals-6-7-10-11-13)                                      | kept     |       0.955 | the machine commits what arbitration would have chosen anyway        |
| 7      | [mechanical inflections](#interlude--mechanical-tuning-evals-6-7-10-11-13)                                        | reverted |       0.952 | cheap candidates are worth what they cost                            |
| 8      | [specificity instruction](#interlude--the-instruction-family-and-the-exception-evals-2-8-9-14-15)                 | reverted |       0.949 | a well-aimed instruction measured flat, twice                        |
| 9      | [theme in every prompt (alone)](#interlude--the-instruction-family-and-the-exception-evals-2-8-9-14-15)           | reverted |       0.952 | context the model can infer is noise                                 |
| 10     | [lexicon pattern offers](#interlude--mechanical-tuning-evals-6-7-10-11-13)                                        | kept     |       0.960 | real words as material: record-low breakage and off-pool rates       |
| 11     | [relaxed offers (cap 10)](#interlude--mechanical-tuning-evals-6-7-10-11-13)                                       | kept     |       0.959 | cost down — and it exposed "offered and ignored"                     |
| **12** | **[seed offers into pools](#eval-12--seed-offers-into-the-pools--reverted-and-the-constraint-located)**           | reverted |       0.955 | THYME sat in the pool; BASIL got picked — the pick is the bottleneck |
| 13     | [reopen wrong pins](#interlude--mechanical-tuning-evals-6-7-10-11-13)                                             | reverted |       0.953 | 23 reopens, 0 fixes: the pick does not change its mind               |
| 14     | [near-miss warning (arbitrate)](#interlude--the-instruction-family-and-the-exception-evals-2-8-9-14-15)           | kept     |       0.957 | at the line; the real win was the no-leakage rule                    |
| 15     | [worked examples + theme (arbitrate)](#interlude--the-instruction-family-and-the-exception-evals-2-8-9-14-15)     | kept     |       0.959 | demonstrations moved the pick; instructions never did                |
| **16** | **[prompt unification](#eval-16--prompt-unification--kept-the-programs-best-pair)**                               | kept     |       0.968 | theme compounds with examples — best pair, tightest spread           |
| **17** | **[volume demand (8–10 candidates)](#eval-17--demand-810-candidates--reverted-volume-drowned-the-pick)**          | reverted |       0.954 | a fuller tail of same-quality guesses is pure decoy load             |
| **18** | **[o3 at arbitration only](#eval-18--a-reasoning-model-behind-arbitration-only--kept-the-largest-gain-recorded)** | kept     |   **0.981** | buy capability exactly where the measurement points                  |

---

## Eval 1 · Measure before fixing — the first big jump (0.77 → 0.87)

The baseline scored 0.771. Before changing anything, every wrong answer was classified:
**78.8% were the wrong length** (`MARTEN` for a 5-letter STOAT), 17.9% clashed at a crossing —
96.7% of errors broke a rule the grid itself could check. That table dictated the architecture:
validate, then repair what failed.

The first repair loop measured **+0.000**. A 3-puzzle smoke test showed why: told `JALAPENO`
was one letter too long, the model returned `JALAPEN` — satisfying the length rule by mangling
the word. One added paragraph (_never truncate or pad; a wrong-size synonym means a different
word_) turned the same loop into **+0.09**, landing at 0.854–0.876 and the first fully-solved
puzzles. The single highest-leverage sentence in the project.

## Eval 3 · The number that wouldn't move — the biggest jump (0.87 → 0.94)

Across six prompt and structure configurations, pre-repair exact-match never left ~0.775. That
frozen number was the diagnosis: initial solve quality was a **capability ceiling** no
scaffolding touched. The one-flag experiment it justified:

| model        | mean of 2 sweeps |        solved |
| ------------ | ---------------: | ------------: |
| gpt-5.4-mini |            0.867 |       5–6 /40 |
| **gpt-5.4**  |        **0.939** | **13–16 /40** |

+0.072 — 3.5× the noise band, the first change to clear the protocol. The scaffolding
transferred: on the stronger model, repair's value shifted from salvaging entries to _finishing
puzzles_. Token counts per sweep were nearly identical, so the cost trade is purely the
per-token price gap.

## Eval 4 · Candidate pools × model size — one clean 2×2

The remaining failure mode was two plausible answers fighting over a shared cell. The
architecture splits repair into roles: the **model proposes** up to 10 candidates per failing
slot, the **machine filters** (wrong lengths, previously invalidated answers, contradictions of
validated crossers) and **commits what is certain** without a call. Only contested slots cost
an arbitration call. Exclusion is mechanical because asking the model not to repeat rejected
answers was ignored 28–37 times per sweep; a deleted candidate cannot be chosen.

Judged as one clean eval — both models × both architectures, two sweeps per cell, the decision
rule registered before the small-model results were read:

|              | plain repair |             candidate pools |                            |
| ------------ | -----------: | --------------------------: | -------------------------- |
| gpt-5.4-mini |        0.867 | **0.916** (solved 0 → 8–12) | **+0.049 — 2.4× the band** |
| gpt-5.4      |        0.939 |        0.952 (solved 16–19) | +0.013 — within noise      |

The finding the matrix was built to expose: **structure substitutes for capability.** On the
weak model the architecture repairs +0.14 with a fixed:broken ratio of **116:5**, closing most
of the gap to the strong model at small-model prices. On the strong model it is a within-noise
nudge. Two lessons came along: noise bands are per-model (gpt-5.4 varies ~0.006, mini 0.022),
and a test caught a bug that would have banned the _correct_ side of every crossing conflict —
a conflict condemns the pair, not either word.

## Eval 5 · Candidates-first solve — built, measured once, removed

The idea: have the initial solve list up to 5 ranked candidates per slot, and seed the repair
pools from those fallbacks so most propose calls become free. A recall probe gated it before
any agent code was written and passed the registered threshold. The feature was wired in and
measured end-to-end:

|                         | baseline (10 sweeps) | `--alternates 5` (1 sweep) |
| ----------------------- | -------------------: | -------------------------: |
| pre-repair exact-match  |                0.905 |                      0.905 |
| post-repair exact-match |          0.954–0.965 |                  **0.939** |
| solved                  |            16–22 /40 |                  **9 /40** |
| propose calls           |               52–101 |                          8 |

One sweep sufficed — solved fell below half the baseline minimum while the identical pre-repair
line acquitted the solve call. Seeding worked exactly as designed on cost, and that was the
problem: repair-time proposals see violation reasons and pinned letters; solve-time fallbacks
are generated blind. The cheap candidates crowded out the informed ones and puzzle-finishing
collapsed. The lesson worth the tuition: **a per-slot recall gate cannot certify a board-level
property.**

## Interlude · The instruction family, and the exception (Evals 2, 8, 9, 14, 15)

Five experiments tried to change model behavior with words: extra context and a worked task
example (2), a specificity instruction (8), a theme line in every prompt (9), pasted telemetry
(the first draft of 14). All measured flat or worse — the pattern became the project's first
law: _instructions and inferable context do not move the number._ The exception defined the
law's true shape: **worked examples of specific measured failures** (15 — BASIL vs THYME,
RESPIRATORY vs RESPIRATION, invented clues only) halved _in hand, lost at the pick_ in both
sweeps. Eval 14 also fixed something non-negotiable along the way: a draft had paired a real
corpus clue with its real answer — that is the answer key, and a gain bought that way is not a
gain. Demonstrations, never dictation; and never leak.

## Interlude · Mechanical tuning (Evals 6, 7, 10, 11, 13)

The machine side was tuned by the same protocol.

Kept:

- **committing the best-ranked agreeing pair** (6) — same answers as arbitration, ~10% fewer calls
- **offering pattern-fitting dictionary words in the propose prompt** (10) — record-low breakage
  and off-pool rates
- **relaxing the offer cap** (11) — cost down, nothing worse

Reverted:

- **auto-derived inflections** (7) — plausible plurals committed mechanically and broke entries
- **reopening validated crossers at dead ends** (13) — 23 reopens, 22 incumbent re-wins, 0 fixes

The keeps hand the model better material or save calls; the reverts inject cheap certainty the
pick then trusts too much.

## Eval 12 · Seed offers into the pools — reverted, and the constraint located

Eval 11 left offered truths ignored in the prompt, so this made them pool candidates:
provenance-tagged, ranked like proposals, barred from mechanical commits, reachable only
through arbitration.

|                      |    cap-10 offers (Eval 11) |        seeded pools (2 sweeps) |
| -------------------- | -------------------------: | -----------------------------: |
| exact-match          | 0.958 · 0.960 (mean 0.959) | 0.956 · 0.954 (mean **0.955**) |
| solved               |                18 · 18 /40 |                    21 · 18 /40 |
| fixed : broken       |                46:8 · 45:7 |                   48:8 · 46:10 |
| arbitration off-pool |                  30% · 39% |                  **19% · 24%** |
| crossing conflicts   |                    18 · 17 |                        23 · 22 |

Reverted: mean below the 0.957 line, conflicts and breakage up. The off-pool rate halving
proves delivery worked — and that delivery was never the constraint. THYME sat viable in the
pool; the pick took BASIL. The truth had now been placed in the prompt (11) and in the pool
(12), and the pick still went to the model's favorite. The constraint is **discrimination at
the pick** — whatever comes next must change how the choice is made, not what the chooser is
handed.

## Eval 16 · Prompt unification — kept, the program's best pair

Three deltas shipped together at the user's direction: theme restored to every prompt, the
failure patterns adapted into the propose prompt as _generation_ guidance (propose the
variants — RESPIRATION and RESPIRATORY, DISC and DISK — and let the crossings decide), and a
third arbitrate example (spelling ties are decided by pinned letters, never preference).

|                           |              Eval 15 state |             unified (2 sweeps) |
| ------------------------- | -------------------------: | -----------------------------: |
| exact-match               | 0.971 · 0.948 (mean 0.959) | 0.965 · 0.971 (mean **0.968**) |
| solved                    |                22 · 17 /40 |                21 · **23** /40 |
| fixed : broken            |               47:3 · 46:12 |                    52:5 · 49:4 |
| in hand, lost at the pick |                      3 · 6 |                      6 · **2** |
| asked, never generated    |                    18 · 31 |                    20 · **17** |

Kept, decisively: the highest pair mean and tightest spread (0.006) recorded, solved 23/40 a
new record. The notable reversal: the theme line that measured below the floor alone (Eval 9)
earns its place inside the unified set. The law in refined form: _demonstrations embedded
where the decision happens_ move the number; context and instructions alone do not.

## Eval 17 · Demand 8–10 candidates — reverted, volume drowned the pick

Pool analysis showed "up to 10" earned a median of **2 candidates per slot** — clear
satisficing — so the wording became a floor, with a variety demonstration.

|                           |              Eval 16 state |       volume demand (2 sweeps) |
| ------------------------- | -------------------------: | -----------------------------: |
| exact-match               | 0.965 · 0.971 (mean 0.968) | 0.946 · 0.962 (mean **0.954**) |
| candidates generated      |                       ~550 |                    1698 · 1625 |
| arbitration off-pool      |                     29–42% |        **19% · 14%** (records) |
| in hand, lost at the pick |                      6 · 2 |                     **15 · 9** |
| asked, never generated    |                    20 · 17 |                        21 · 20 |

Reverted at the floor. The demand worked perfectly — pools tripled, picks stayed in-pool at
record rates — and the number fell anyway: the extra candidates held no more truth while
tripling the decoys the pick had to beat. Generation volume is not the bottleneck; the quality
of the tail is. Corollary: any future volume increase must ship _with_ a stronger judge.

## Eval 18 · A reasoning model behind arbitration only — kept, the largest gain recorded

Three evals diagnosed the same constraint from different sides: truth in the prompt was
ignored (11), truth in the pool lost the pick (12), volume drowned the pick (17). That pointed
at one unpulled lever: a stronger judge, paid for only where judging happens.
`--arbitrate-model o3` swaps the model for the arbitration call alone (~38 small calls per
sweep); solve and propose stay on gpt-5.4.

|                           |              Eval 16 state |      o3 arbitration (2 sweeps) |
| ------------------------- | -------------------------: | -----------------------------: |
| exact-match               | 0.965 · 0.971 (mean 0.968) | 0.983 · 0.980 (mean **0.981**) |
| solved                    |                21 · 23 /40 |                **29 · 28** /40 |
| fixed : broken            |                52:5 · 49:4 |                    47:2 · 46:6 |
| in hand, lost at the pick |                      6 · 2 |                          1 · 5 |
| asked, never generated    |                    20 · 17 |                      **8 · 9** |
| o3 output tokens          |                          — |       327k · 319k (~8.6k/call) |

Kept, decisively: +0.013 over the previous best pair and +6 puzzles solved. Two mechanism
notes: the not-in-lexicon misses (RASPBERRIES-class) largely vanished — a reasoning judge
derives them from pattern plus clue, which no word list could offer; and off-pool arbitration
_rose_ while accuracy soared — a strong judge's off-pool picks are corrections, where a weak
judge's were churn. The cost is honest: ~8.6k reasoning tokens per contested slot, partly
offset by repair converging earlier. The project's oldest law, confirmed at the end as at the
start: capability moves the number — the craft is buying it only where the measurement says it
is needed.
