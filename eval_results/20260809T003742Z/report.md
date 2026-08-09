# Crossword eval

- model: `gpt-5.4-mini`
- run: 2026-08-09T00:37:42+00:00
- repair calls: 77 (on top of 40 solve calls)

**overall exact-match: 0.876** (684/781 entries)

**full-puzzle solved: 0.150** (6/40 puzzles)

## repair gain

```
exact-match  pre-repair : 0.778
exact-match  post-repair: 0.876
             gain       : +0.097
solved       pre-repair : 0/40
solved       post-repair: 6/40
```

## failure modes (post-repair)

| Failure mode | Count | Share |
|---|---:|---:|
| Wrong length | 34 | 35.1% |
| Length OK, conflicts at a crossing | 47 | 48.5% |
| Undetectable (plausible, fits, still wrong) | 16 | 16.5% |
| Missing / empty | 0 | 0.0% |

total wrong: 97

### by difficulty

| difficulty | Wrong length | Length OK, conflicts at a crossing | Undetectable (plausible, fits, still wrong) | Missing / empty |
|---|---:|---:|---:|---:|
| easy | 7 | 16 | 4 | 0 |
| hard | 16 | 17 | 9 | 0 |
| medium | 11 | 14 | 3 | 0 |

## findings

## Findings

The dominant failure mode is **length-correct answers that conflict at a crossing** (47/97 wrong). The sample suggests the solver often produces a semantically related but wrong fill, then cannot reconcile it with intersecting entries. Examples include **THYME → OREGA**, **LETTUCE → SPINACH**, **CAYENNE → JALAPEO**, and **NUTMEG → CLOVEB**; these look like plausible topical guesses, but they are not the correct grid-consistent answers. By contrast, the wrong-length errors often look like near-misses or truncated/extra-character outputs, e.g. **WATERMELON → WATERMEL**, **RESPIRATION → RESPIRAION**, and **SPECIES → SPECIESS**, suggesting imperfect length control or spelling normalization.

Failure rates are notably worse on **hard** puzzles than on easy/medium: exact-match is lower, and hard has more wrong entries overall. Fully solved puzzles are rare (6/40), and none of the hard puzzles were fully solved. Theme differences are visible but modest; **science** and **technology** are strongest, while **music**, **sports**, and **animals/movies** are weaker. The evidence does not clearly show a theme-specific failure mechanism beyond topical confusions in some clue sets.

Concrete improvements to test:
1. Add a **hard constraint / reranking stage** that filters or penalizes candidate fills whose length or crossings are inconsistent, especially for early guesses.
2. Improve **crossing-aware search** by scoring candidate answers jointly with intersecting entries, so semantically plausible but grid-incompatible guesses are rejected earlier.

## by difficulty

| difficulty | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| easy | 13 | 0.901 | 2/13 |
| hard | 13 | 0.823 | 0/13 |
| medium | 14 | 0.897 | 4/14 |

## by theme

| theme | puzzles | exact-match | solved |
| --- | ---: | ---: | ---: |
| animals | 5 | 0.845 | 1/5 |
| food | 3 | 0.910 | 1/3 |
| history | 2 | 0.891 | 0/2 |
| movies | 2 | 0.850 | 0/2 |
| music | 6 | 0.823 | 0/6 |
| nature | 6 | 0.890 | 0/6 |
| science | 6 | 0.922 | 2/6 |
| sports | 6 | 0.848 | 0/6 |
| technology | 4 | 0.918 | 2/4 |
