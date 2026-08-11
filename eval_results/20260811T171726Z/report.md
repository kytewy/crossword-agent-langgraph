# Crossword eval

- model: `gpt-5.4`
- run: 2026-08-11T17:17:26+00:00
- repair calls: 43 propose + 38 arbitrate (on top of 40 solve calls)
- tokens (gpt-5.4-2026-03-05): 120,322 in / 19,099 out
- tokens (o3-2025-04-16): 58,446 in / 327,252 out

**overall exact-match: 0.983** (768/781 entries)

**full-puzzle solved: 0.725** (29/40 puzzles)

## repair gain

```
exact-match  pre-repair : 0.908
exact-match  post-repair: 0.983
             gain       : +0.076
solved       pre-repair : 6/40
solved       post-repair: 29/40

entries      fixed      : 61
             broken     : 2
             net        : +59
```

per-round exact-match:

```
after solve    : 0.908
after repair 1: 0.973   (+0.065)
after repair 2: 0.983   (+0.010)
```

## candidate pools

```
candidates generated    : 415
deleted: wrong length   : 69
deleted: already tried  : 1
deleted: pattern clash  : 63
committed mechanically  : 110
committed by arbitration: 62 (38 calls, 29 outside pool)
non-word wrong answers  : 2
```

## failure modes (post-repair)

| Failure mode | Count | Share |
|---|---:|---:|
| Wrong length | 0 | 0.0% |
| Length OK, conflicts at a crossing | 2 | 15.4% |
| Undetectable (plausible, fits, still wrong) | 11 | 84.6% |
| Missing / empty | 0 | 0.0% |

total wrong: 13

### was the right answer ever in hand?

```
in hand, lost at the pick : 1
deleted by the filter     : 0
asked, never generated    : 8 (8 in lexicon)
never entered repair      : 4
```

in hand but lost, slot by slot:
- hard__music__023 A5: expected AUTOGENIC, kept ENDOGENIC

never generated, slot by slot:
- easy__history__016 D6: expected GEOSPHERE, got GRASSLAND [lexicon]
- easy__nature__018 A15: expected ATI, got ARI [lexicon]
- easy__technology__017 D2: expected PEN, got KEY [lexicon]
- hard__animals__020 A14: expected BOMBILATE, got BOMBINATE [lexicon]
- medium__sports__004 D1: expected LOSS, got LOSE [lexicon]
- medium__sports__014 A8: expected BARREL, got PORTAL [lexicon]
- medium__sports__014 D1: expected BIB, got TOP [lexicon]
- medium__technology__007 A11: expected SWIM, got SWAM [lexicon]

### by difficulty

| difficulty | Wrong length | Length OK, conflicts at a crossing | Undetectable (plausible, fits, still wrong) | Missing / empty |
|---|---:|---:|---:|---:|
| easy | 0 | 0 | 4 | 0 |
| hard | 0 | 1 | 4 | 0 |
| medium | 0 | 1 | 3 | 0 |

## Findings

The dominant failure mode is **undetectable wrong fills**: **11/13 (84.6%)** of errors are plausible answers that fit the grid, with **no wrong-length or missing entries** at all. This points to a weakness in **semantic clue resolution / answer ranking**, not grid construction. The samples show both common-semantic confusions and lexical mistakes: **PIG → DOG** for “Omnivorous domesticated mammal with a short snout,” **ATI → ARI** for “Place of origin,” and **BOMBILATE → BOMBINATE** for “To make a humming sound, like a bee.” Some examples also suggest the model can produce fluent but clue-inappropriate substitutes (**GEOSPHERE → GRASSLAND** for “Solid part of the earth”). A few samples appear inconsistent with the clue/answer pair (e.g. **PEN → KEY** with a clue about landform), so the evidence does not support stronger conclusions beyond semantic misselection.

Crossing-based errors are rare: **2/13 (15.4%)**, e.g. **BIB → BRA** and **LOSS → LOSE**, which look like near-synonym or part-of-speech confusions that crossings could not fully disambiguate.

By difficulty, failures are fairly even in entry accuracy (**easy 0.985, medium 0.985, hard 0.979**), with hard only slightly worse. By theme, **sports (0.952)** and **animals (0.964)** stand out as the weakest slices; **food, movies, and science** are perfect on this set.

Two testable improvements:
1. Add a **clue-aware reranker** that scores candidate fills for exact definition fit, including POS/tense and domain cues.
2. Expand candidate generation with **crossword-specific vocabulary and orthographic variants** (rare words, proper forms, near-homophones) to reduce plausible-but-wrong lexical substitutions.

## by difficulty

| difficulty | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| easy | 13 | 0.985 | 9/13 |
| hard | 13 | 0.979 | 9/13 |
| medium | 14 | 0.985 | 11/14 |

## by theme

| theme | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| animals | 5 | 0.964 | 2/5 |
| food | 3 | 1.000 | 3/3 |
| history | 2 | 0.978 | 1/2 |
| movies | 2 | 1.000 | 2/2 |
| music | 6 | 0.992 | 5/6 |
| nature | 6 | 0.992 | 5/6 |
| science | 6 | 1.000 | 6/6 |
| sports | 6 | 0.952 | 3/6 |
| technology | 4 | 0.976 | 2/4 |
