# The Journey: Eighteen Evals from 0.77 to 0.98

An agentic system to solve crossword puzzles — and the evaluation harness.

**98% success rate on entries; 73% of puzzles solved perfectly**

- 40 puzzles (15×15, 9 themes × 3 difficulties) with 781 entries
- Input is the crossword, hints and lengths
- Compare to ground truth at the end as an eval

### Check here for an example of how to perform error analysis

[Example eval report (o3 arbitration, 0.980)](../eval_results/20260811T171814Z/report.md)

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
the word. One added paragraph (_never truncate or pad; a wrong-size synonym means a different
word_) turned the same loop into **+0.09**, landing at 0.854–0.876 and the first fully-solved
puzzles. The single highest-leverage sentence in the project.

## Eval 2 · Three ideas that did not move the needle — and what they taught

Each sounded right. Each was measured against two runs of the identical config, which differ by
up to **0.022** — the noise band that became the project's rulebook.

| Idea                                     | Result               | Lesson                                                            |
| ---------------------------------------- | -------------------- | ----------------------------------------------------------------- |
| Re-open a failure's crossing entries too | 0.798 vs 0.854       | Re-asking about validated answers broke 48 fixing 66              |
| Show repair the whole board so far       | 0.808                | More context ≠ more constraint; the pointed hint carried the gain |
| Worked example in the prompt             | pre-repair unchanged | The model didn't need the task explained                          |

A fourth idea — constraint-first solving where the model may only _choose_ from dictionary
candidates — was killed for **zero API dollars** by a measurement script: the dictionary covers
only 82.4% of true answers (no `SCUBA`, no `GUINEAPIG`, no plurals), and at real repair states a
top-15 candidate list contains the right answer 16% of the time. The pattern across all four:
**instructions and extra context measured flat; only mechanisms moved the number.**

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
puzzles_. Token counts per sweep were nearly identical, making the cost trade purely the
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

|              | plain repair |             candidate pools |                            |
| ------------ | -----------: | --------------------------: | -------------------------- |
| gpt-5.4-mini |        0.867 | **0.916** (solved 0 → 8–12) | **+0.049 — 2.4× the band** |
| gpt-5.4      |        0.939 |        0.952 (solved 16–19) | +0.013 — within noise      |

The finding the matrix was built to expose: **structure substitutes for capability.** On the
weak model the architecture repairs +0.14 with a fixed:broken ratio of **116:5**, closing most
of the gap to the strong model at small-model prices. On the strong model it is a within-noise
nudge. Neither cell alone tells the story; the pair does.

Two lessons came with it. A noise band calibrated on one model nearly mis-judged another —
gpt-5.4's runs vary by ~0.006, not mini's 0.022 — so bands are per-model now. And the first
implementation had a bug the tests caught before it shipped: banning every failed answer would
have banned the _correct_ side of every crossing conflict forever. A conflict condemns the pair,
not either word.

---

## Eval 5 · Candidates-first solve — built, measured once, removed

The idea: have the initial solve list up to 5 ranked candidates per slot, and seed the repair
pools from those fallbacks so most propose calls become free. A recall probe gated it before any
agent code was written — top-1 accuracy held, and for wrong slots the gold answer appeared among
the alternates often enough to clear the registered 40% threshold. Stage 1 passed; the feature
was wired in behind `--alternates` and measured end-to-end:

|                         | baseline (10 sweeps) | `--alternates 5` (1 sweep) |
| ----------------------- | -------------------: | -------------------------: |
| pre-repair exact-match  |                0.905 |                      0.905 |
| post-repair exact-match |          0.954–0.965 |                  **0.939** |
| solved                  |            16–22 /40 |                  **9 /40** |
| propose calls           |               52–101 |                          8 |

One sweep sufficed — solved fell below half the baseline minimum and exact-match landed ~3× the
gpt-5.4 noise band under it, while the identical pre-repair line acquitted the solve call
entirely. The mechanism: seeding worked exactly as designed on cost (8 propose calls), and that
was the problem. Repair-time propose calls see the violation reason and the letters pinned by
validated crossers; solve-time fallbacks are generated blind. The cheap candidates crowded out
the informed ones, fixes stopped coordinating across the board, and puzzle-finishing collapsed.

The lesson worth the tuition: **a per-slot recall gate cannot certify a board-level property.**
The probe measured that the right answers were _reachable_; it could not measure whether blind
seeds would substitute for context-rich proposals inside the loop. Feature, prompt, flag, and
probe all removed — this note and the run (`eval_results/20260810T165222Z`, untracked) are what
remain.

## Eval 6 · Best-ranked pair commits — kept: same quality, fewer model calls

The machine's pair rule required a _unique_ agreeing combination at a conflicted
crossing; anything ambiguous went to arbitration. The experiment: commit the
**best-ranked** agreeing pairing instead (pool order already encodes model
confidence, then lexicon signals), arbitrating only when _nothing_ agrees.
Decision rule registered first: keep if the two-sweep mean holds the band
(em ≥ 0.954, solved ≥ 16) with a clear arbitration-call drop; the canary was
fixed:broken (code-committed pairs breaking entries).

|                   | baseline | best-pair (2 sweeps) |
| ----------------- | -------: | -------------------: |
| exact-match       |    0.954 |        0.955 · 0.955 |
| solved            |   19 /40 |          19 · 18 /40 |
| arbitration calls |       49 |              43 · 45 |
| fixed : broken    |    54:11 |        46:10 · 43:10 |

Kept. Quality is within noise — which is itself the finding: the pairs the
machine now commits are evidently the ones arbitration would have chosen, so
the ~10% of arbitration calls saved bought the same answers for free. The
ambiguity-goes-to-the-model doctrine is now scoped to genuine dead ends:
empty pools and crossings where no pairing agrees.

## Eval 7 · Mechanical inflections — reverted: free candidates, real damage

The idea: when a proposal misses the slot length, derive standard inflections
(BLUEBERRY → BLUEBERRIES, suffix swaps only, never truncation) and judge them
like any candidate. Mechanical, zero prompt changes, guardrails tested offline.

|                | baseline |         inflections (2 sweeps) |
| -------------- | -------: | -----------------------------: |
| exact-match    |    0.954 | 0.948 · 0.956 (mean **0.952**) |
| solved         |   19 /40 |                    17 · 22 /40 |
| fixed : broken |    54:11 |                  47:10 · 53:16 |

Reverted: the mean fell below the registered 0.954 floor, with elevated
breakage in the second sweep. The mechanism is the same one that killed the
candidates-first solve: a derived plural that fits is often plausible-but-
wrong, and a _lone_ fitting variant commits mechanically — the certainty
rules amplified the noise instead of filtering it. Cheap candidates are worth
what they cost; that is now a twice-measured law of this codebase.

## Eval 8 · A specificity paragraph in the propose prompt — reverted, flat-negative

Against the dominant failure mode (length-correct crossing conflicts born as
generic near-synonyms), a paragraph was added to the propose prompt:
"Specificity beats category ... prefer the candidate whose meaning matches the
clue's exact words." Registered rule: keep only on real improvement (mean
em ≥ 0.957, or conflicts −25% with the floor held) -- prompts that measure
flat get reverted here.

|                    | baseline | specificity (2 sweeps) |
| ------------------ | -------: | ---------------------: |
| exact-match        |    0.954 |          0.949 · 0.949 |
| solved             |   19 /40 |            18 · 18 /40 |
| crossing conflicts |        — |                19 · 18 |

Two identical 0.949s, conflicts unmoved. Reverted. That makes the pattern a
three-time law: Eval 2's extra context, Eval 5's cheap candidates, and now a
well-aimed instruction — none of them moved the number. Mechanisms move it.

## Eval 9 · Theme line in every prompt — reverted, below the floor

The corpus tags every puzzle with a theme the solver never saw. A
`Theme: animals` line was added to `render_prompt`, reaching all three call
sites (solve, propose, arbitrate — verified per message). Target: grid-legal
wrong answers (PEN vs KEY) that never enter repair, plus themed vocabulary
(the berry traps). Measured with the new truth instrumentation in place.

|                      | baseline (141508Z) |    theme (2 sweeps) |
| -------------------- | -----------------: | ------------------: |
| exact-match          |              0.964 |       0.949 · 0.954 |
| solved               |             20 /40 |         16 · 16 /40 |
| never entered repair |                  5 |               4 · 3 |
| never generated      |     16 of 28 wrong | 27 of 40 · 27 of 36 |

Reverted: both sweeps at or below the 0.954 floor with the lowest solved
counts of any kept configuration, and the berry traps multiplied instead of
shrinking (RASPBERRIES→CRANBERRIES ×4 in sweep one). A food puzzle's clues
already say food — the line told the model nothing it could not infer, while
nudging fills toward theme-typical (wrong) neighbors. The never-entered-repair
target moved within noise. Fourth instance of the law: context the model can
already infer does not move the number.

## Eval 10 · Lexicon pattern offers in the propose prompt — kept

`Lexicon.candidates(length, pattern)` existed for exactly this and was never
wired in. The propose node now computes up to 6 frequency-ranked real words
fitting each failing slot's pinned letters (ruled-out answers excluded,
slots with no pinned letters skipped) and the slot block offers them as
material with the open-set caveat — 17.6% of truth is absent from web2, so
the list must never read as closed. Offers are logged per round in the trace.

|                      | baseline (141508Z) |              offers (2 sweeps) |
| -------------------- | -----------------: | -----------------------------: |
| exact-match          |              0.964 | 0.956 · 0.964 (mean **0.960**) |
| solved               |             20 /40 |                    18 · 18 /40 |
| fixed : broken       |               56:7 |                    44:6 · 51:3 |
| non-word wrong       |                 11 |                         13 · 9 |
| arbitration off-pool |        45/93 (48%) |     29/85 (34%) · 38/106 (36%) |

Kept under the registered rule (mean em ≥ 0.957): 0.960, with the two lowest
breakage counts and the two lowest off-pool rates ever recorded — handed real
words, the pick stays in the pool. The direct target moved differently than
predicted: never-generated stayed ~20 absolute but the _other_ buckets
drained (lost-at-pick 6→4, deleted 1→0), i.e. offers convert would-be
selection losses rather than generation losses. Of the remaining
never-generated slots, 14/41 had no pinned letters to offer from and 27/41
got an offer the truth wasn't in — the tuning knobs (offer count, the
pinned-letter gate) and the coverage ceiling, in that order.

## Eval 11 · Relaxed offers (cap 6 → 10, fetch 12 → 24) — kept, and it moved the bottleneck

Rank analysis of Eval 10's traces predicted the raise would catch truths at
ranks 7-11 of the pattern-fitted list (RESPIRATION at 7, GEOSPHERE at 11).

|                      |            cap 6 (Eval 10) |              cap 10 (2 sweeps) |
| -------------------- | -------------------------: | -----------------------------: |
| exact-match          | 0.956 · 0.964 (mean 0.960) | 0.958 · 0.960 (mean **0.959**) |
| solved               |                18 · 18 /40 |                    18 · 18 /40 |
| fixed : broken       |                44:6 · 51:3 |                    46:8 · 45:7 |
| arbitration off-pool |                  34% · 36% |                      30% · 39% |
| tokens in            |                202k · 214k |                    194k · 185k |

Kept: the rule holds (mean ≥ 0.957), cost went _down_, nothing degraded. But
the predicted conversions did not materialize — never-generated stayed flat,
because the rescued truths moved from "absent from the offer" to **"offered
and ignored"** (2 → 4: RESPIRATION, REBOUND, HIPPOPOTAMUS, EPIDEMIOLOGY all
sat in the prompt and were never proposed). The offer construction is no
longer the constraint; the advisory nature of offers is. The next mechanism
is pool seeding — offered words entering the pools as machine-provenance
candidates (barred from lone-survivor auto-commit, per the cheap-candidates
law) so an offered truth cannot be skipped.

## Eval 12 · Seed offers into the pools — reverted, and the law sharpened

Eval 11 left offered truths ignored in the prompt, so this made them pool
candidates: `Candidate.source` provenance, seeded words judged and ranked
like proposals but barred from the mechanical commit rules (the
cheap-candidates law applied by type), reachable only through arbitration.

|                      |    cap-10 offers (Eval 11) |        seeded pools (2 sweeps) |
| -------------------- | -------------------------: | -----------------------------: |
| exact-match          | 0.958 · 0.960 (mean 0.959) | 0.956 · 0.954 (mean **0.955**) |
| solved               |                18 · 18 /40 |                    21 · 18 /40 |
| fixed : broken       |                46:8 · 45:7 |                   48:8 · 46:10 |
| arbitration off-pool |                  30% · 39% |                  **19% · 24%** |
| crossing conflicts   |                    18 · 17 |                        23 · 22 |

Reverted: mean below the 0.957 line, conflicts and breakage up. The off-pool
rate halving proves delivery worked -- and that delivery was never the
constraint. THYME sat viable in the pool; the pick took BASIL. The truth has
now been placed in the prompt (11) and in the pool (12), and the pick still
goes to the model's favorite. The constraint is **discrimination at the
pick** -- whatever comes next must change how the choice is made, not what
the chooser is handed.

## Eval 13 · Reopen wrong pins (bounded backtracking) — reverted after one sweep

The 31%-empty-pool finding said wrong pins (grid-legal wrong crossers whose
letters delete every correct candidate) leave slots unfillable. The mechanism:
a slot with zero viable candidates that still fails next round reopens up to
2 of its validated crossers as synthetic violations -- pins dissolve, the
region re-decides jointly, and the reopened incumbent competes for its own
slot at high confidence so an innocent crosser re-wins free.

One sweep: 0.953, 19/40, broken 15, round 2 net +0.000. The mechanism counter
ended it early: **23 reopen events -- 22 re-committed the incumbent, 0 fixes,
1 made an entry worse.** Told to reconsider, the model re-proposes its own
answer, and the high-confidence incumbent re-wins. The pick does not change
its mind -- the same constraint Eval 12 measured, from the other side. One
sweep sufficed: a mechanism that fired 23 times and fixed nothing cannot be
rescued by run-to-run variance.

## Eval 14 · Near-miss warning in the arbitrate prompt — kept, at the line

A hand-written prompt block (pasted eval telemetry plus a real clue-answer
pair) measured 0.958/0.950 and contained answer-key leakage -- the corpus
clue "Small, red, sweet-tart berries" paired with RASPBERRIES hands the model
that slot's answer. The leakage had to go regardless; the block's one sound
idea (near-miss permutations: RESPIRATORY where the clue wants RESPIRATION)
was distilled to four lines with no telemetry and no corpus text.

|                |      user block (2 sweeps) |     concise version (2 sweeps) |
| -------------- | -------------------------: | -----------------------------: |
| exact-match    | 0.958 · 0.950 (mean 0.954) | 0.951 · 0.963 (mean **0.957**) |
| solved         |                21 · 18 /40 |                    17 · 18 /40 |
| fixed : broken |              — · 13 broken |                    38:9 · 49:3 |

Kept: the mean lands exactly on the registered 0.957 line, so the rule keeps
it -- recorded honestly as at-the-line, with a wide spread (0.951 is below
the floor) and a family record of 0-for-5 that says treat this as variance
until a third measurement says otherwise. What is _not_ negotiable is the
lesson that came with it: never pair a real clue with its real answer in any
prompt -- that is the answer key, and a gain bought that way is not a gain.

## Eval 15 · Arbitrate few-shots + theme — kept, widest spread on record

Two worked examples of the measured failure behaviors (settling instead of
discriminating: BASIL vs THYME; permutation near-miss: RESPIRATORY for
RESPIRATION), both with invented clues per the leakage rule, plus a
`Theme:` line in the arbitrate message only (the solve stays theme-blind
per Eval 9).

|                           | before (Eval 14 state) |   few-shots + theme (2 sweeps) |
| ------------------------- | ---------------------: | -----------------------------: |
| exact-match               |          0.951 · 0.963 | 0.971 · 0.948 (mean **0.959**) |
| solved                    |            17 · 18 /40 |                    22 · 17 /40 |
| fixed : broken            |            38:9 · 49:3 |                   47:3 · 46:12 |
| in hand, lost at the pick |                     ~9 |                      **3 · 6** |

Kept by the rule (mean ≥ 0.957) with the widest pair spread of the program
(0.023; sweep two below the floor). The credible part is the target metric:
lost-at-pick fell in both sweeps -- showing the behavior, not instructing
it, is the first prompt-side change to move the pick. Sweep one is also the
program's record (0.971). Treat the headline as noisy, the mechanism as
real, and re-read this entry before adding more examples: each one is paid
for on every arbitrate call.

## Eval 16 · Prompt unification — kept, the program's best pair

User-directed bundle, three deltas at once (attribution limited by design):
theme restored to `render_prompt` so every call sees it; the failure
patterns adapted into PROPOSE*PROMPT as \_generation* guidance (propose the
variants -- RESPIRATION and RESPIRATORY, DISC and DISK -- and let the
crossings decide); a third arbitrate example (spelling ties are decided by
pinned letters, never preference).

|                           |              Eval 15 state |             unified (2 sweeps) |
| ------------------------- | -------------------------: | -----------------------------: |
| exact-match               | 0.971 · 0.948 (mean 0.959) | 0.965 · 0.971 (mean **0.968**) |
| solved                    |                22 · 17 /40 |                21 · **23** /40 |
| fixed : broken            |               47:3 · 46:12 |                    52:5 · 49:4 |
| in hand, lost at the pick |                      3 · 6 |                      6 · **2** |
| asked, never generated    |                    18 · 31 |                    20 · **17** |
| pre-repair exact-match    |              0.914 · 0.904 |                  0.913 · 0.913 |

Kept, decisively: mean 0.968 with a 0.006 spread -- the highest pair mean
and the tightest consistency recorded, both sweeps at or above the old
single-run record, solved 23/40 a new record. Notable reversal: the theme
line that measured below the floor alone (Eval 9) earns its place inside
the unified set -- context and worked examples appear to compound where
each alone was noise. Never-generated finally moved (17 is the record low)
with the variants block pointing at it. The lesson joins the law book in
refined form: instructions do not move the number; _demonstrations
embedded where the decision happens_ do.

## Eval 17 · Demand 8–10 candidates + variety demo — reverted, volume drowned the pick

Pool analysis showed "up to 10" earned a median of 2 candidates per slot
(98% of pools below the cap) -- clear satisficing, so the wording became a
floor ("propose 8 to 10") with a variety demonstration (obvious first,
then MUKLUKS-class tail words).

|                           |              Eval 16 state |       volume demand (2 sweeps) |
| ------------------------- | -------------------------: | -----------------------------: |
| exact-match               | 0.965 · 0.971 (mean 0.968) | 0.946 · 0.962 (mean **0.954**) |
| candidates generated      |                       ~550 |                    1698 · 1625 |
| arbitration off-pool      |                     29–42% |        **19% · 14%** (records) |
| in hand, lost at the pick |                      6 · 2 |                     **15 · 9** |
| asked, never generated    |                    20 · 17 |                        21 · 20 |
| fixed : broken            |                52:5 · 49:4 |                   44:14 · 49:9 |

Reverted at the floor. The demand worked perfectly -- pools tripled, picks
stayed in-pool at record rates -- and the number fell anyway, because the
extra candidates did not contain more truth (never-generated unmoved) while
tripling the plausible decoys the pick must beat (lost-at-pick 2-6 → 15/9,
breakage up). Generation volume is not the bottleneck; the _quality of the
tail_ is, and a fuller tail of same-quality guesses is pure decoy load.
Corollary for the road map: any future volume increase must ship WITH a
stronger judge, never alone.

## Eval 18 · A reasoning model behind arbitration only — kept, the largest gain recorded

Three evals diagnosed the same constraint from different sides: truth in the
prompt was ignored (11), truth in the pool lost the pick (12), volume drowned
the pick (17). The conclusion — discrimination at the pick is the bottleneck
— pointed at one lever never pulled: a stronger judge, paid for only where
judging happens. `--arbitrate-model o3` swaps the model for the arbitration
call alone (~38 small calls per sweep); solve and propose stay on gpt-5.4.

|                           |              Eval 16 state |      o3 arbitration (2 sweeps) |
| ------------------------- | -------------------------: | -----------------------------: |
| exact-match               | 0.965 · 0.971 (mean 0.968) | 0.983 · 0.980 (mean **0.981**) |
| solved                    |                21 · 23 /40 |                **29 · 28** /40 |
| fixed : broken            |                52:5 · 49:4 |                    47:2 · 46:6 |
| in hand, lost at the pick |                      6 · 2 |                          1 · 5 |
| asked, never generated    |                    20 · 17 |                      **8 · 9** |
| o3 output tokens          |                          — |       327k · 319k (~8.6k/call) |

Kept, decisively: +0.013 mean over the previous best pair, +6 puzzles
solved, every truth bucket at or near record lows. Two mechanism notes:
the not-in-lexicon generation misses (RASPBERRIES-class) largely vanished
-- a reasoning judge derives them from pattern plus clue, which no word
list could offer; and off-pool arbitration ROSE (42-47%) while accuracy
soared -- a strong judge's off-pool picks are corrections, where a weak
judge's were churn. The cost is honest: ~8.6k reasoning tokens per
contested slot, the dominant cost line of the sweep, partly offset by
repair converging earlier. The project's oldest law, confirmed at the end
as at the start: capability moves the number -- the craft is buying it
only where the measurement says it is needed.

## What I'd do next

1. **Richer failure modes in the evaluation** — split *undetectable* into clue ambiguity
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
