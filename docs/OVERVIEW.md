# The Crossword Agent, in Plain Language

*One page: how it works, and how it came to work that way. Technical details live in the
[README](../README.md); the full experiment log with every number is [JOURNEY.md](JOURNEY.md).*

## How it works

Think of three players at one table: a **solver**, a **rule-checker**, and a **judge**.

1. **The solver fills in the whole puzzle at once.** It sees the empty grid and every clue
   together, so it can use crossings the way a person does. It never sees the answer key.
2. **The rule-checker looks for what cannot be right.** It knows nothing about meanings — only
   the grid's own physics: is every answer the right length, made of letters, and in agreement
   with the words crossing it? Anything that breaks a rule gets sent back. Anything *provably*
   wrong (wrong length) goes on a ban list, and banned answers are deleted by code from then on
   — they cannot sneak back in.
3. **For each broken slot, the solver brainstorms alternatives.** The prompt hands it
   everything useful: which letters are already locked in by trustworthy crossing words, real
   dictionary words that would fit those letters (offered as raw material, never as the only
   options), what has already failed and why, and worked examples of the mistakes it tends to
   make — like answering RESPIRATORY when the clue wants RESPIRATION.
4. **Code settles what is certain; the judge settles the rest.** If only one candidate survives
   the rules, it's written in without another model call. Genuinely ambiguous slots go to the
   judge — a reasoning model, used *only* here — which weighs each candidate against the clue's
   exact words and the crossings, and picks.
5. **Check, repair, check again — then, and only then, the answer key.** The loop runs at most
   a couple of rounds. Grading happens strictly afterward, so the score is honest: nothing the
   solver did was ever informed by the answers.

Result on the 40-puzzle benchmark: **98% of entries correct, 29 of 40 puzzles perfect** —
against 91% for the same base model retrying on its own.

## How it got here

Eighteen numbered experiments, each run twice and judged against a pre-registered bar; ideas
that measured flat or worse were reverted and written down. The beats that shaped the design:

- **Asking nicely doesn't work.** The first big fix was mechanical: the model kept re-proposing
  answers it had been told were wrong (dozens of times per run), until code simply deleted them.
  That lesson repeated five times in politer forms — instructions, warnings, pasted statistics —
  and never once moved the score. *(Evals 2, 8, 9, 14)*
- **Give material, not rules.** A 234k-word dictionary made things better only when used gently:
  as ranked suggestions fitting the known letters. Used firmly — as a filter, as auto-generated
  word variants, as force-fed candidates — it made things worse every time. *(Evals 5, 7, 10, 12)*
- **Show, don't tell.** The only prompt changes that ever moved the number were worked examples
  of specific past mistakes — a near-miss inflection, a spelling tie that only crossings can
  settle. Demonstrations changed behavior where instructions never did. *(Evals 15, 16)*
- **Find the real bottleneck before spending.** Purpose-built instrumentation classifies every
  miss: was the right answer *in hand and passed over*, filtered out, never thought of, or
  invisible to the rules entirely? That analysis showed the weak point wasn't generating answers
  — it was *choosing* between them. More candidates without a better chooser actually lowered
  the score. *(Evals 11, 13, 17)*
- **Buy capability precisely.** With the bottleneck located, one expensive reasoning model was
  placed at exactly that decision point — about 38 small calls per run, nowhere else. Largest
  single improvement in the project's history. *(Eval 18)*

The meta-lesson, which is really the project's method: **measure twice, keep what earns its
number, revert what doesn't, and write down why.** The reverted ideas were not wasted — each
one located a wall, and the walls are what pointed to the door.
