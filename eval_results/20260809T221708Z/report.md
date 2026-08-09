# Crossword eval

- model: `gpt-5.4`
- run: 2026-08-09T22:17:08+00:00
- repair calls: 55 propose + 49 arbitrate (on top of 40 solve calls)
- tokens (gpt-5.4-2026-03-05): 180,975 in / 23,688 out

**overall exact-match: 0.954** (745/781 entries)

**full-puzzle solved: 0.475** (19/40 puzzles)

## repair gain

```
exact-match  pre-repair : 0.899
exact-match  post-repair: 0.954
             gain       : +0.055
solved       pre-repair : 5/40
solved       post-repair: 19/40

entries      fixed      : 54
             broken     : 11
             net        : +43
```

per-round exact-match:

```
after solve    : 0.899
after repair 1: 0.939   (+0.040)
after repair 2: 0.954   (+0.015)
```

## candidate pools

```
candidates generated    : 543
deleted: wrong length   : 103
deleted: already tried  : 0
deleted: pattern clash  : 123
committed mechanically  : 127
committed by arbitration: 105 (49 calls, 50 outside pool)
non-word wrong answers  : 22
```

## failure modes (post-repair)

| Failure mode | Count | Share |
|---|---:|---:|
| Wrong length | 4 | 11.1% |
| Length OK, conflicts at a crossing | 17 | 47.2% |
| Undetectable (plausible, fits, still wrong) | 15 | 41.7% |
| Missing / empty | 0 | 0.0% |

total wrong: 36

### by difficulty

| difficulty | Wrong length | Length OK, conflicts at a crossing | Undetectable (plausible, fits, still wrong) | Missing / empty |
|---|---:|---:|---:|---:|
| easy | 2 | 6 | 8 | 0 |
| hard | 1 | 10 | 5 | 0 |
| medium | 1 | 1 | 2 | 0 |

## findings

## Findings

The dominant failure mechanism is **crossing-conflict errors**: **17/36 (47.2%)** wrong entries are the right length but disagree with crossings. The samples suggest this is driven by the model producing **semantically plausible alternatives** before cross-checking fully resolves them. Examples: **BLUEBERRIES** for *“Small, red, sweet-tart berries”* (expected **RASPBERRIES**), **ANISED** for **NUTMEG**, **MEDIUM** for **MATRIX**, and **INSPIRATION** for **RESPIRATION**. The **15/36 (41.7%) undetectable** errors show the same root issue in a harder form: plausible fills that also fit the grid, e.g. **BUREK** for **BAGEL**, **MANGE** for **MINCE**, **SKOAL** for **STOAT**. So the main problem looks less like search failure and more like **weak clue discrimination / answer ranking among plausible candidates**.

By difficulty, **hard** has the most crossing conflicts (**10**) while **easy** has the most undetectables (**8**). That fits the slice accuracies: **medium** is much stronger (**0.985, 268/272; 10/14 solved**) than both **easy** (**0.941, 256/272; 5/13 solved**) and **hard** (**0.932, 221/237; 4/13 solved**). By theme, **food** is the weakest slice (**0.910, 61/67; 0/3 solved**), and several sample confusions are food-related, but the evidence here is limited.

Two testable improvements:
1. **Re-rank candidates jointly with crossings**, penalizing clue-consistent answers that create downstream letter conflicts.
2. **Improve clue-answer discrimination with contrastive training or retrieval over near-synonyms/hypernyms**, targeting cases like RASPBERRIES/CRANBERRIES/BLUEBERRIES and RESPIRATION/INSPIRATION.

## by difficulty

| difficulty | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| easy | 13 | 0.941 | 5/13 |
| hard | 13 | 0.932 | 4/13 |
| medium | 14 | 0.985 | 10/14 |

## by theme

| theme | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| animals | 5 | 0.940 | 2/5 |
| food | 3 | 0.910 | 0/3 |
| history | 2 | 1.000 | 2/2 |
| movies | 2 | 0.975 | 1/2 |
| music | 6 | 0.968 | 3/6 |
| nature | 6 | 0.945 | 2/6 |
| science | 6 | 0.961 | 4/6 |
| sports | 6 | 0.943 | 3/6 |
| technology | 4 | 0.965 | 2/4 |
