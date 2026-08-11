# Crossword eval

- model: `gpt-5.4`
- run: 2026-08-11T17:18:14+00:00
- repair calls: 45 propose + 36 arbitrate (on top of 40 solve calls)
- tokens (gpt-5.4-2026-03-05): 121,673 in / 19,217 out
- tokens (o3-2025-04-16): 54,984 in / 319,244 out

**overall exact-match: 0.980** (765/781 entries)

**full-puzzle solved: 0.700** (28/40 puzzles)

## repair gain

```
exact-match  pre-repair : 0.919
exact-match  post-repair: 0.980
             gain       : +0.060
solved       pre-repair : 7/40
solved       post-repair: 28/40

entries      fixed      : 53
             broken     : 6
             net        : +47
```

per-round exact-match:

```
after solve    : 0.919
after repair 1: 0.967   (+0.047)
after repair 2: 0.980   (+0.013)
```

## candidate pools

```
candidates generated    : 428
deleted: wrong length   : 66
deleted: already tried  : 0
deleted: pattern clash  : 63
committed mechanically  : 106
committed by arbitration: 57 (36 calls, 26 outside pool)
non-word wrong answers  : 4
```

## failure modes (post-repair)

| Failure mode | Count | Share |
|---|---:|---:|
| Wrong length | 0 | 0.0% |
| Length OK, conflicts at a crossing | 4 | 25.0% |
| Undetectable (plausible, fits, still wrong) | 12 | 75.0% |
| Missing / empty | 0 | 0.0% |

total wrong: 16

### was the right answer ever in hand?

```
in hand, lost at the pick : 5
deleted by the filter     : 0
asked, never generated    : 9 (7 in lexicon)
never entered repair      : 2
```

in hand but lost, slot by slot:
- easy__technology__017 A10: expected RESPIRATION, kept VENTILATION
- hard__music__013 A17: expected CENTRIFUGAL, kept CASTRENSIAN
- hard__music__023 A5: expected AUTOGENIC, kept ENDOGENIC
- hard__nature__008 D1: expected WAHOO, kept SHEAT
- medium__nature__008 D6: expected PALEONTOLOGY, kept PARASITOLOGY

never generated, slot by slot:
- easy__food__001 A10: expected RASPBERRIES, got CRANBERRIES [not in lexicon]
- easy__nature__018 A15: expected ATI, got ARI [lexicon]
- easy__science__002 A4: expected MUSCLE, got TISSUE [lexicon]
- easy__science__002 D1: expected RESPIRATION, got RESPIRATORY [lexicon]
- hard__animals__020 A14: expected BOMBILATE, got BOMBINATE [lexicon]
- hard__music__013 D14: expected XERIC, got DRIER [lexicon]
- hard__nature__008 A10: expected DOPPLER, got HAPPIER [lexicon]
- hard__sports__014 D8: expected DRAGONFLICK, got FINGERFLICK [not in lexicon]
- medium__music__013 D9: expected INTERMONTANE, got INVERMONTANE [lexicon]

### by difficulty

| difficulty | Wrong length | Length OK, conflicts at a crossing | Undetectable (plausible, fits, still wrong) | Missing / empty |
|---|---:|---:|---:|---:|
| easy | 0 | 1 | 5 | 0 |
| hard | 0 | 2 | 6 | 0 |
| medium | 0 | 1 | 1 | 0 |

## Findings

The dominant failure mode is **undetectable wrong fills**: **12 of 16 errors (75.0%)**, versus **4 crossing conflicts (25.0%)** and **0** wrong-length/missing entries. The pattern in the examples suggests the solver often lands on a **plausible same-length answer that matches the clue loosely or semantically but not exactly**, so crossings cannot disambiguate it. Examples: **RESPIRATION → RESPIRATORY** for “Process of breathing,” **MUSCLE → TISSUE** for “Band or bundle of fibrous tissue…,” **PEN → KEY** for “A piece of land almost surrounded by water,” and **BOMBILATE → BOMBINATE**. Even some crossing-conflict cases show the same root issue—strong but wrong semantic guesses such as **RASPBERRIES → CRANBERRIES** and **PALEONTOLOGY → PARASITOLOGY**.

By difficulty, **hard** has the lowest entry accuracy (**0.966**) and as many undetectable errors as **easy** (**6 vs 5**), while **medium** is clearly better (**0.993**) with only **2** total errors. By theme, **music** and **nature** are the weakest slices (**0.968** and **0.969** exact-match, respectively), while **history** and **movies** are perfect in this sample. The evidence supports a difficulty effect and some theme variation, but not a single, universal theme-specific mechanism.

Two testable improvements:
1. Add a **definition-faithfulness reranker** that prefers exact denotational matches over near-synonyms/morphological variants (e.g., penalize *RESPIRATORY* for a process clue).
2. Increase use of **crossing-aware uncertainty handling**: when multiple clue-plausible fills exist, keep alternatives longer and defer commitment until crossings provide stronger evidence.

## by difficulty

| difficulty | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| easy | 13 | 0.978 | 9/13 |
| hard | 13 | 0.966 | 7/13 |
| medium | 14 | 0.993 | 12/14 |

## by theme

| theme | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| animals | 5 | 0.988 | 4/5 |
| food | 3 | 0.985 | 2/3 |
| history | 2 | 1.000 | 2/2 |
| movies | 2 | 1.000 | 2/2 |
| music | 6 | 0.968 | 3/6 |
| nature | 6 | 0.969 | 3/6 |
| science | 6 | 0.981 | 5/6 |
| sports | 6 | 0.981 | 4/6 |
| technology | 4 | 0.976 | 3/4 |
