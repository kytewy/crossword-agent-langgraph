# Crossword eval

- model: `gpt-5.4`
- run: 2026-08-11T16:34:38+00:00
- repair calls: 52 propose + 46 arbitrate (on top of 40 solve calls)
- tokens (gpt-5.4-2026-03-05): 207,589 in / 22,435 out

**overall exact-match: 0.965** (754/781 entries)

**full-puzzle solved: 0.525** (21/40 puzzles)

## repair gain

```
exact-match  pre-repair : 0.913
exact-match  post-repair: 0.965
             gain       : +0.052
solved       pre-repair : 6/40
solved       post-repair: 21/40

entries      fixed      : 46
             broken     : 5
             net        : +41
```

per-round exact-match:

```
after solve    : 0.913
after repair 1: 0.956   (+0.044)
after repair 2: 0.965   (+0.009)
```

## candidate pools

```
candidates generated    : 499
deleted: wrong length   : 63
deleted: already tried  : 0
deleted: pattern clash  : 79
committed mechanically  : 114
committed by arbitration: 90 (46 calls, 29 outside pool)
non-word wrong answers  : 14
```

## failure modes (post-repair)

| Failure mode | Count | Share |
|---|---:|---:|
| Wrong length | 2 | 7.4% |
| Length OK, conflicts at a crossing | 16 | 59.3% |
| Undetectable (plausible, fits, still wrong) | 9 | 33.3% |
| Missing / empty | 0 | 0.0% |

total wrong: 27

### was the right answer ever in hand?

```
in hand, lost at the pick : 6
deleted by the filter     : 0
asked, never generated    : 20 (8 in lexicon)
never entered repair      : 1
```

in hand but lost, slot by slot:
- easy__technology__017 A10: expected RESPIRATION, kept VENTILATION
- hard__music__023 A5: expected AUTOGENIC, kept ENDOGENIC
- hard__nature__008 A10: expected DOPPLER, kept ADOPTED
- medium__nature__018 A14: expected MUFFIN, kept STEFAN
- medium__sports__004 D1: expected LOSS, kept LOSE
- medium__sports__014 D3: expected YELLOWCARD, kept ADMONITION

never generated, slot by slot:
- easy__food__001 A10: expected RASPBERRIES, got BLUEBERRIES [not in lexicon]
- easy__food__011 A2: expected NUTMEG, got ANISES [lexicon]
- easy__food__011 A12: expected RASPBERRIES, got CRANBERRIES [not in lexicon]
- easy__food__021 A13: expected RASPBERRIES, got CRANBERRIES [not in lexicon]
- easy__history__016 D6: expected GEOSPHERE, got GRASSLAND [lexicon]
- easy__nature__018 A15: expected ATI, got SRC [lexicon]
- easy__nature__018 A21: expected RASPBERRIES, got BANEBERRIES [not in lexicon]
- hard__animals__000 D6: expected BUFFALOFISH, got MUSKELLUNGE [not in lexicon]
- hard__animals__010 D5: expected BUFFALOFISH, got GARPIKEFISH [not in lexicon]
- hard__animals__020 A14: expected BOMBILATE, got DRONINGLY [lexicon]
- hard__movies__019 D13: expected GRUYERE, got RACLETT [not in lexicon]
- hard__music__003 D10: expected SYNCHRONISED, got SYNCHRONIZED [not in lexicon]
- ... and 8 more

### by difficulty

| difficulty | Wrong length | Length OK, conflicts at a crossing | Undetectable (plausible, fits, still wrong) | Missing / empty |
|---|---:|---:|---:|---:|
| easy | 0 | 5 | 3 | 0 |
| hard | 2 | 5 | 5 | 0 |
| medium | 0 | 6 | 1 | 0 |

### Findings

The dominant failure mode is **length-correct answers that conflict at crossings**: 16 of 27 wrong entries (59.3%). The examples suggest the solver often produces a **plausible same-length semantic substitute** rather than the exact target, and the grid then catches it. This is especially visible for repeated clue patterns: *“Small, red, sweet-tart berries”* yields **BLUEBERRIES** or **CRANBERRIES** instead of **RASPBERRIES**, and *“Fragrant spice made from a seed”* yields **ANISES** instead of **NUTMEG**. Another example is **MUSKELLUNGE** for **BUFFALOFISH**: thematically close, length-matched, but wrong.

The **undetectable** errors (9 of 27, 33.3%) show the same underlying issue in a harder form: plausible fills that also fit crossings, e.g. **GRASSLAND** for **GEOSPHERE**, **VENTILATION** for **RESPIRATION**, **RACLETT** for **GRUYERE**. This indicates a weakness in clue-specific discrimination, not just grid consistency.

By difficulty, **hard** is worst overall (0.949 exact match; only 4/13 fully solved) and is the only slice with wrong-length failures (2). **Medium** has the most crossing-conflict errors (6) but the best solve rate (10/14), so those mistakes may be more isolated. By theme, **sports** is notably weakest (0.924), and both wrong-length examples are sports, specifically the repeated **DRAGONFLICK** clue.

Two testable improvements:
1. Add stronger **candidate reranking with clue-faithfulness features** to distinguish near-synonyms/hypernyms when multiple same-length fills are possible.
2. Build a **memorized lexicon / retrieval step for repeated clue-answer pairs**, especially domain terms (e.g. sports jargon like **DRAGONFLICK**).

## by difficulty

| difficulty | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| easy | 13 | 0.971 | 7/13 |
| hard | 13 | 0.949 | 4/13 |
| medium | 14 | 0.974 | 10/14 |

## by theme

| theme | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| animals | 5 | 0.964 | 2/5 |
| food | 3 | 0.940 | 0/3 |
| history | 2 | 0.978 | 1/2 |
| movies | 2 | 0.975 | 1/2 |
| music | 6 | 0.984 | 4/6 |
| nature | 6 | 0.953 | 3/6 |
| science | 6 | 0.990 | 5/6 |
| sports | 6 | 0.924 | 2/6 |
| technology | 4 | 0.988 | 3/4 |
