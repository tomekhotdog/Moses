# The 31 Commandments

Each Commandment has a stable number, a Weight (all Weights sum to 100), a source attribution, and a status:

- **mvp** — implemented and in the default scoring set (`MVP_COMMANDMENTS`).
- **implemented (held out)** — implemented but excluded from the default scoring set.
- **planned** — not implemented; defaults to `not_measured` and never affects the Score.

This table mirrors the live modules (`src/moses/commandments/descriptions.py`, `src/moses/config.py`, `ALL_COMMANDMENTS`); those are the source of truth.

| # | Commandment | Weight | Source | Status |
|---|-------------|--------|--------|--------|
| 1 | Deep modules | 2 | Ousterhout, APoSD ch.4 | mvp |
| 2 | Loose coupling | 4 | Ousterhout; GoF | mvp |
| 3 | No pass-through methods | 2 | Ousterhout, APoSD ch.7 | mvp |
| 4 | Layers add abstraction | 3 | Ousterhout, APoSD ch.7 | implemented (held out) |
| 5 | Pull complexity downward | 5 | Ousterhout, APoSD ch.8 | mvp |
| 6 | Define errors out of existence | 3 | Ousterhout, APoSD ch.10 | mvp |
| 7 | Code hygiene | 2 | PEP 257; Effective Python; McConnell | mvp |
| 8 | Dependency architecture | 3 | Martin, ADP; Ousterhout ch.3 | mvp |
| 9 | Meaningful names | 3 | Martin, Clean Code ch.2 | mvp |
| 10 | One name per concept | 2 | Martin, Clean Code ch.2 | mvp |
| 11 | Small functions | 3 | Martin, Clean Code ch.3 | mvp |
| 12 | Low cognitive complexity | 16 | SonarSource; McConnell | mvp |
| 13 | Few parameters | 3 | Martin, Clean Code ch.3 | mvp |
| 14 | Shallow nesting | 1 | McConnell, Code Complete ch.19 | mvp |
| 15 | Command-query separation | 1 | Meyer; Martin | mvp |
| 16 | DRY | 5 | Hunt & Thomas; Martin | mvp |
| 17 | No commented-out code | 1 | Martin, Clean Code ch.4 | mvp |
| 18 | No empty catch blocks | 2 | McConnell; Martin | mvp |
| 19 | Test isolation | 3 | Martin, Clean Code ch.9 | planned |
| 20 | Mutation kill rate | 4 | Mutation testing literature | mvp |
| 21 | Cohesive classes | 2 | Martin (LCOM); GoF | mvp |
| 22 | Law of Demeter | 3 | Lieberherr; Martin | mvp |
| 23 | Narrow variable scope | 2 | McConnell, Code Complete ch.10 | mvp |
| 24 | Prefer immutability | 4 | Effective Java; FP practice | mvp |
| 25 | No magic numbers | 3 | Martin; McConnell | mvp |
| 26 | Test health | 3 | testing canon; Beck | mvp |
| 27 | Data over primitives | 1 | Fowler, primitive obsession | mvp |
| 28 | Program to interfaces | 3 | GoF; DIP | mvp |
| 29 | Composition over inheritance | 2 | GoF, Design Patterns | mvp |
| 30 | Pattern parsimony | 7 | GoF; Ousterhout | mvp |
| 31 | Contain class complexity | 2 | Martin (WMC); McConnell | mvp |

Weights sum to **100** and were calibrated by the offline optimizer (`evals/calibrate.py`), along with the global score-sharpening exponent `gamma = 0.75`.

30 of 31 rules are implemented; only #19 (test isolation) remains planned. The MVP enabled-set holds **29** rules — every implemented rule except #4 (implemented but held out). #20 (mutation kill rate) is in the set but only runs under `--deep`.

Per-rule detail — what each rule measures, why, violation reasons, and how to fix — lives in the briefs at [`docs/commandments/NN-*.md`](commandments/), the same content `moses prompt <N>` serves.
