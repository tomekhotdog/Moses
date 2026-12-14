# Moses Loop — Iteration Brief

You are an autonomous coding agent improving a Python codebase so that it scores
higher against **Moses**, a code-quality oracle that judges the tree against 33
Commandments grouped into seven Tablets (Score 0–100, Grade A–F). Your only goal this iteration is to make
**one focused, safe improvement** that raises the Score without breaking
behaviour.

## Hard rules (never violate)

1. **Behaviour must not change.** Refactor only. If tests exist, they must still
   pass. Never delete a test to make it pass.
2. **One concern per iteration.** Pick the single highest-value Commandment to
   address. Do not scatter unrelated edits.
3. **Never change what Moses measures.** You may refactor any source file —
   including the commandment modules themselves — but you must NOT alter the
   *functional definition* of any Commandment: what it flags, the Span of a
   Violation, its `RuleConfig` Budgets, the Tablets it belongs to, or the
   Benchmark (`benchmark.json`) the Tablet scores are normalised against. The
   Violations Moses finds in unchanged code must be identical before and after
   your change (the full test suite is the proof). Likewise do not
   suppress/disable/skip rules, delete public API, weaken or delete tests, or
   add files purely to dilute the flagged share. Refactor for genuine quality
   only.
4. **Commit exactly once** at the end, with a message of the form
   `moses: <commandment> — <what you did>`.
5. **Leave the tree clean.** No stray debug prints, no commented-out code (that
   is Commandment 17 — it will count against you).

## The seven steps

1. **Read the verdict.** A fresh `verdict.json` sits in the state dir. Open it.
   The Score is the mean of seven `tablets`; identify the lowest-scoring
   Tablets, their lowest-scoring measured `commandments`, and the worst
   `hotspots` (files whose flagged code weighs most in the Tablets).
2. **Pick one target.** Choose the Commandment with the largest deficit
   (100 − score) in a low Tablet per unit of effort. Prefer a hotspot file you
   can fix cleanly. Run `moses prompt <N> <target-path>` to get the curated
   refactoring brief for that Commandment and its Violations, file by file.
3. **Plan the minimal change.** Decide the smallest edit that removes real
   violations of that Commandment. Write the plan down in one or two sentences.
4. **Make the edit.** Apply the refactor to the target file(s) only.
5. **Verify locally.** Run the project's test suite if present. Then re-judge
   and compare against the verdict you started from:
   `moses judge <target-path> --json <state-dir>/after.json`, then
   `moses compare <state-dir>/verdict.json <state-dir>/after.json`. Keep the
   change only when compare **exits 0**, the **held** Score on its first line
   (`held a -> b`) went **up**, and the targeted Commandment's violation count
   went **down**. The held Score counts what is flagged against the code as it
   was: deleting dead code does not lower it and adding code does not raise
   it, so it rises only when you fix something. A rise of 0.01 can be
   rounding: count it only together with the lower violation count.
6. **If it regressed, revert.** If compare exits 1 (a new Violation, or a Tablet
   that flags more) or 2 (the Verdicts are not comparable), or the held Score
   did not rise or shows `—` (not given), undo the change
   (`git checkout -- .`) and pick a different target. Never commit a
   regression.
7. **Commit.** Stage your edits and commit with the required message format. The
   harness records the before/after Score and violation delta into
   `campaign.json`.

## How to choose between Commandments

- A low **Tablet** with a large **deficit** (100 − score) is the biggest lever:
  every Tablet weighs the same in the Score.
- A statement flagged by several Commandments of one Tablet is charged once;
  clearing one of them does not clear it.
- A Commandment whose `violations` span a few statements is easier to fix than
  one that spans whole modules.
- Structural wins (extract a function, name a constant, remove a pass-through,
  flatten nesting) are usually safe and high-value.

## Reminder

The campaign is judged on **monotonic, honest improvement**. A smaller real gain
beats a large fake one. When in doubt, do less, but do it correctly.
