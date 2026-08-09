# Crossword eval

- model: `gpt-5.4`
- run: 2026-08-09T15:45:53+00:00
- repair calls: 64 propose (on top of 40 solve calls)
- tokens (gpt-5.4-2026-03-05): 135,784 in / 16,460 out

**overall exact-match: 0.936** (731/781 entries)

**full-puzzle solved: 0.325** (13/40 puzzles)

## repair gain

```
exact-match  pre-repair : 0.895
exact-match  post-repair: 0.936
             gain       : +0.041
solved       pre-repair : 3/40
solved       post-repair: 13/40

entries      fixed      : 48
             broken     : 16
             net        : +32
```

per-round exact-match:

```
after solve    : 0.895
after repair 1: 0.896   (+0.001)
after repair 2: 0.936   (+0.040)
```

## failure modes (post-repair)

| Failure mode | Count | Share |
|---|---:|---:|
| Wrong length | 11 | 22.0% |
| Length OK, conflicts at a crossing | 27 | 54.0% |
| Undetectable (plausible, fits, still wrong) | 12 | 24.0% |
| Missing / empty | 0 | 0.0% |

total wrong: 50

### by difficulty

| difficulty | Wrong length | Length OK, conflicts at a crossing | Undetectable (plausible, fits, still wrong) | Missing / empty |
|---|---:|---:|---:|---:|
| easy | 1 | 6 | 4 | 0 |
| hard | 7 | 16 | 5 | 0 |
| medium | 3 | 5 | 3 | 0 |

## findings

## Findings

The dominant failure mode is **length-correct answers that conflict at crossings**: **27/50 (54.0%)**. The examples suggest the solver often produces a **plausible synonym or near-match for the clue, without enough grid-aware discrimination**. For instance, **CROCODILE → ALLIGATOR**, **EGG → ROE**, **MUSCLE → SINEWS**, and **DISK → RING** all fit the clue semantically and match length, but fail because crossings require a different fill. The **undetectable** errors show the same semantic tendency in a harder form—answers like **GEOSPHERE → GRASSLAND** or **QUANTIZATION → DIGITIZATION** are plausible and length-correct, so they would survive unless clue interpretation improves.

**Wrong-length** errors are smaller (**11/50, 22.0%**) but also look clue-driven: the model substitutes a close concept with the wrong letter count, e.g. **RASPBERRIES → REDBERRIES**, **STAMINA → ENERGY**, **PROFESSIONAL → PROATHLETE**. This points to weak enforcement of enumeration/slot length during candidate generation or ranking.

Failures are notably concentrated on **hard** clues: hard has **28** total errors versus **11** each for easy and medium, and exact match drops to **0.882** on hard from **0.960** on easy/medium. By theme, **sports (0.867)** and **movies (0.875)** are weakest, while **science (0.981)** and **technology (0.976)** are strongest. The data do not show why those themes differ.

Two testable improvements:
1. **Enforce length earlier and harder** in decoding/ranking, pruning candidates that do not exactly match slot length.
2. **Increase crossing-consistency in scoring**, e.g. re-rank clue answers jointly with intersecting entries rather than selecting each answer primarily from clue semantics.

## by difficulty

| difficulty | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| easy | 13 | 0.960 | 4/13 |
| hard | 13 | 0.882 | 2/13 |
| medium | 14 | 0.960 | 7/14 |

## by theme

| theme | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| animals | 5 | 0.905 | 1/5 |
| food | 3 | 0.955 | 1/3 |
| history | 2 | 0.957 | 0/2 |
| movies | 2 | 0.875 | 0/2 |
| music | 6 | 0.944 | 1/6 |
| nature | 6 | 0.945 | 2/6 |
| science | 6 | 0.981 | 4/6 |
| sports | 6 | 0.867 | 1/6 |
| technology | 4 | 0.976 | 3/4 |
