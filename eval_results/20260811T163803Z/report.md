# Crossword eval

- model: `gpt-5.4`
- run: 2026-08-11T16:38:03+00:00
- repair calls: 67 propose + 55 arbitrate (on top of 40 solve calls)
- tokens (gpt-5.4-2026-03-05): 244,361 in / 24,057 out

**overall exact-match: 0.971** (758/781 entries)

**full-puzzle solved: 0.575** (23/40 puzzles)

## repair gain

```
exact-match  pre-repair : 0.913
exact-match  post-repair: 0.971
             gain       : +0.058
solved       pre-repair : 6/40
solved       post-repair: 23/40

entries      fixed      : 49
             broken     : 4
             net        : +45
```

per-round exact-match:

```
after solve    : 0.913
after repair 1: 0.960   (+0.047)
after repair 2: 0.967   (+0.006)
after repair 3: 0.971   (+0.004)
```

## candidate pools

```
candidates generated    : 570
deleted: wrong length   : 71
deleted: already tried  : 0
deleted: pattern clash  : 106
committed mechanically  : 117
committed by arbitration: 105 (55 calls, 42 outside pool)
non-word wrong answers  : 10
```

## failure modes (post-repair)

| Failure mode | Count | Share |
|---|---:|---:|
| Wrong length | 1 | 4.3% |
| Length OK, conflicts at a crossing | 13 | 56.5% |
| Undetectable (plausible, fits, still wrong) | 9 | 39.1% |
| Missing / empty | 0 | 0.0% |

total wrong: 23

### was the right answer ever in hand?

```
in hand, lost at the pick : 2
deleted by the filter     : 1
asked, never generated    : 17 (8 in lexicon)
never entered repair      : 3
```

in hand but lost, slot by slot:
- easy__history__006 D16: expected CHICKEN, kept POULAIN
- medium__music__003 A6: expected REBOUND, kept INBOUND

never generated, slot by slot:
- easy__food__001 A10: expected RASPBERRIES, got CRANBERRIES [not in lexicon]
- easy__food__011 A2: expected NUTMEG, got ANISES [lexicon]
- easy__food__011 D8: expected MUSHROOMS, got TOADSTOOL [not in lexicon]
- easy__food__021 A13: expected RASPBERRIES, got CRANBERRIES [not in lexicon]
- easy__history__016 D6: expected GEOSPHERE, got GRASSLAND [lexicon]
- easy__nature__018 A15: expected ATI, got NID [lexicon]
- easy__nature__018 A21: expected RASPBERRIES, got CRANBERRIES [not in lexicon]
- easy__science__002 A4: expected MUSCLE, got TISSUE [lexicon]
- easy__science__002 D1: expected RESPIRATION, got RESPIRATORY [lexicon]
- hard__animals__020 A14: expected BOMBILATE, got HUMMINGLY [lexicon]
- hard__music__003 D10: expected SYNCHRONISED, got SYNCHRONIZED [not in lexicon]
- hard__nature__008 D1: expected WAHOO, got JAGOR [lexicon]
- ... and 5 more

### by difficulty

| difficulty | Wrong length | Length OK, conflicts at a crossing | Undetectable (plausible, fits, still wrong) | Missing / empty |
|---|---:|---:|---:|---:|
| easy | 0 | 7 | 4 | 0 |
| hard | 1 | 4 | 3 | 0 |
| medium | 0 | 2 | 2 | 0 |

## Findings

The dominant failure mode is **length-correct answers that conflict at crossings** (**13/23, 56.5%**). The examples suggest the solver often produces a **semantically plausible synonym or near-match** but not the canonical fill, so crossings are what expose the error: *CRANBERRIES* for **RASPBERRIES**, *ANISES* for **NUTMEG**, and *POULAIN* for **CHICKEN**. This pattern is reinforced by the **9/23 undetectable** errors, which are also mostly plausible clue fits that happen to be wrong, e.g. *TOADSTOOL* for **MUSHROOMS**, *TISSUE* for **MUSCLE**, and *RESPIRATORY* for **RESPIRATION**. Together, the evidence points more to **clue interpretation / answer selection ambiguity** than to search or fill mechanics. There is only **1** wrong-length error.

By difficulty, **medium is clearly strongest** (0.985 exact-match; 11/14 solved), while easy and hard are both lower and close to each other. The easy failures are not just “easy clue” misses; several are repeated food confusions, especially **RASPBERRIES → CRANBERRIES** across multiple puzzles. By theme, **food is the weakest slice** (0.925; 0/3 solved), while **technology is perfect** (1.000; 4/4 solved). History and sports also underperform on fully solved puzzles, but the sample is small.

Two testable improvements:
1. **Add stronger candidate reranking with crossing-awareness**, favoring fills that maximize cross consistency among top semantic candidates.
2. **Train or prompt for crossword-style answer canonicalization** (definition granularity, noun form, expected lexical choice), especially on synonym-heavy themes like food.

## by difficulty

| difficulty | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| easy | 13 | 0.960 | 6/13 |
| hard | 13 | 0.966 | 6/13 |
| medium | 14 | 0.985 | 11/14 |

## by theme

| theme | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| animals | 5 | 0.988 | 4/5 |
| food | 3 | 0.925 | 0/3 |
| history | 2 | 0.957 | 0/2 |
| movies | 2 | 0.975 | 1/2 |
| music | 6 | 0.968 | 3/6 |
| nature | 6 | 0.976 | 4/6 |
| science | 6 | 0.981 | 5/6 |
| sports | 6 | 0.952 | 2/6 |
| technology | 4 | 1.000 | 4/4 |
