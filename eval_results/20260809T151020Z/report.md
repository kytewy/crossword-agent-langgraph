# Crossword eval

- model: `gpt-5.4`
- run: 2026-08-09T15:45:59+00:00
- repair calls: 56 propose + 50 arbitrate (on top of 40 solve calls)
- tokens (gpt-5.4-2026-03-05): 182,680 in / 23,525 out

**overall exact-match: 0.949** (741/781 entries)

**full-puzzle solved: 0.400** (16/40 puzzles)

## repair gain

```
exact-match  pre-repair : 0.913
exact-match  post-repair: 0.949
             gain       : +0.036
solved       pre-repair : 6/40
solved       post-repair: 16/40

entries      fixed      : 42
             broken     : 14
             net        : +28
```

per-round exact-match:

```
after solve    : 0.913
after repair 1: 0.931   (+0.018)
after repair 2: 0.949   (+0.018)
```

## candidate pools

```
candidates generated    : 537
deleted: wrong length   : 97
deleted: already tried  : 0
deleted: pattern clash  : 118
committed mechanically  : 108
committed by arbitration: 113 (50 calls, 56 outside pool)
non-word wrong answers  : 22
```

## failure modes (post-repair)

| Failure mode | Count | Share |
|---|---:|---:|
| Wrong length | 6 | 15.0% |
| Length OK, conflicts at a crossing | 17 | 42.5% |
| Undetectable (plausible, fits, still wrong) | 17 | 42.5% |
| Missing / empty | 0 | 0.0% |

total wrong: 40

### by difficulty

| difficulty | Wrong length | Length OK, conflicts at a crossing | Undetectable (plausible, fits, still wrong) | Missing / empty |
|---|---:|---:|---:|---:|
| easy | 2 | 7 | 9 | 0 |
| hard | 3 | 8 | 5 | 0 |
| medium | 1 | 2 | 3 | 0 |

## findings

## Findings

The dominant failure mechanism is **not length**: only **6/40** errors are wrong-length, while the other **34/40** split evenly between **crossing conflicts** and **undetectable plausible fills** (**17 each**). The examples suggest the solver often produces a semantically plausible answer from the clue but fails to use crossings strongly enough to disambiguate. For instance, **NUTMEG → CARAWY**, **MUSCLE → TENDON**, and **RESPIRATION → INSPIRATION** are clue-related substitutions; **SYNTHESIZE → SYNTHESISE** shows orthographic variation that should be resolved by crossings. There are also repeated clue-specific confusions, especially **RASPBERRIES** being answered as **CRANBERRIES/CRABBERRIES/CRANBERRIE**, appearing in multiple modes, which points to weak answer ranking for near-synonyms / high-overlap strings.

By difficulty, **medium** is clearly stronger (**0.978**, **10/14** solved) than both **easy** (**0.934**, **5/13**) and **hard** (**0.932**, **1/13**). That pattern suggests puzzle-level solving is hurt not just by clue difficulty, but by error propagation on easy/hard sets as well. By theme, **food** (**0.896**, **0/3** solved) and **sports** (**0.914**, **0/6**) are weakest, while **history** is perfect on this sample (**1.000**, **2/2**). The food weakness is supported by several sample failures.

Two concrete improvements:
1. **Increase crossing-aware reranking/backtracking**: penalize entries that create conflicts and reconsider high-overlap alternatives when a clue has multiple plausible fills.
2. **Add answer-normalization and lexical calibration** for common failure types: pluralization, spelling variants, and near-synonym confusions (e.g., *synthesize/synthesise*, berry names, related anatomy terms).

## by difficulty

| difficulty | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| easy | 13 | 0.934 | 5/13 |
| hard | 13 | 0.932 | 1/13 |
| medium | 14 | 0.978 | 10/14 |

## by theme

| theme | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| animals | 5 | 0.940 | 1/5 |
| food | 3 | 0.896 | 0/3 |
| history | 2 | 1.000 | 2/2 |
| movies | 2 | 0.975 | 1/2 |
| music | 6 | 0.952 | 2/6 |
| nature | 6 | 0.961 | 3/6 |
| science | 6 | 0.961 | 4/6 |
| sports | 6 | 0.914 | 0/6 |
| technology | 4 | 0.965 | 3/4 |
