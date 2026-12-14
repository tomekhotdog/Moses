"""Compare two Verdicts: what a change did, and whether the two Verdicts can
be compared at all.

Violations are matched by Fingerprint. ``new``, ``fixed``, ``moved`` and
``persisting`` speak of the Violations the Score counts (unsuppressed):

- ``new``: counted after, not counted before (absent, or suppressed), and
  not a Move;
- ``fixed``: counted before, absent after, and not a Move;
- ``moved``: the Moves, each a (before, after) pair of Violations;
- ``persisting``: counted on both sides;
- ``suppressed``: suppressed after and not before. Suppressing a Violation
  is never fixing it: it leaves ``new`` and ``fixed`` alone and moves
  ``score``, not ``strict_score``.

A suppressed Violation that stays suppressed, or that goes away, is in no
list; the strict Score shows it.

A Fingerprint names the Violation's file, its enclosing symbol and its
ordinal among the Violations of one key (``models.fingerprinted``): code
inserted above changes no Fingerprint, but a rename, a split or a move to
another file changes them all. So after Fingerprint matching, each Violation
left fixed is paired with one left new of the same Commandment and reason:
first within its file, in line order, then across files, in (file, line)
order. Each pair is a Move: the smell changed place, not kind. ``new`` keeps
only what a kind gained, ``fixed`` only what it lost. The cost, accepted:
fixing one Violation and adding another of its kind elsewhere reads as a
Move; the kind's count did not grow, and a Tablet that flags more is still
worse.

The HeldScore is the Score the "after" Verdict gets when each Tablet's
flagged amount is divided by the "before" Verdict's population, on the shipped
Benchmark's curve, and averaged as the Score is: clean code deleted or added
leaves it where it was, so it neither punishes deleting dead code nor rewards
dilution; only flagged amounts move it. It is not given (``None``) when it
cannot be trusted: the Verdicts are not comparable, the "before" Verdict was
scored on another Benchmark, the two did not measure the same Tablets, or a
Tablet does not say what it divides and flags, in the same unit.

Two Verdicts are comparable when the same Moses, against the same Benchmark,
ran the same Commandments under the same configuration over the same scope;
``reasons`` names each difference. A Delta of incomparable Verdicts is still
computed: what it says is not to be trusted.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

from .models import TabletResult, Verdict, Violation
from .normalisation import Benchmark, load_benchmark, score_from_share

VerdictSource = Verdict | dict | str | PathLike


@dataclass(frozen=True)
class Movement:
    """One number before and after; ``change`` is ``None`` when either is."""

    before: float | None
    after: float | None

    @property
    def change(self) -> float | None:
        if self.before is None or self.after is None:
            return None
        return round(self.after - self.before, 4)

    def to_dict(self) -> dict:
        return {"before": self.before, "after": self.after, "change": self.change}


@dataclass(frozen=True)
class TabletMovement:
    """How one Tablet moved. ``population`` and ``flagged`` are what its
    share divides and what it flags, in ``unit`` (statements, or FunctionMass
    for Complexity): a share that fell while ``flagged`` stayed was diluted,
    not fixed."""

    name: str
    score: Movement
    strict_score: Movement
    flagged_share: Movement
    population: Movement
    flagged: Movement
    unit: str | None
    held_score: float | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "score": self.score.to_dict(),
            "held_score": self.held_score,
            "strict_score": self.strict_score.to_dict(),
            "flagged_share": self.flagged_share.to_dict(),
            "population": self.population.to_dict() | {"unit": self.unit},
            "flagged": self.flagged.to_dict(),
        }


@dataclass(frozen=True)
class Delta:
    """What changed between two Verdicts (module docstring)."""

    comparable: bool
    reasons: list[str]
    score: Movement
    held_score: Movement
    strict_score: Movement
    tablets: list[TabletMovement]
    new: list[Violation]
    fixed: list[Violation]
    moved: list[tuple[Violation, Violation]]
    persisting: list[Violation]
    suppressed: list[Violation]

    @property
    def worse_tablets(self) -> list[str]:
        """The Tablets whose score fell and whose ``flagged`` grew, both read
        at two decimals as a saved Verdict holds them: float noise never makes
        a Tablet worse.

        A score that fell while ``flagged`` stayed or shrank is the population
        shrinking (clean code deleted), not a regression; a smell added in
        code that grew enough to dilute it is caught by ``new``. When either
        side does not say what it flags, the score alone decides. A Tablet
        measured on one side only is not worse; it is a comparability matter."""
        return [
            t.name
            for t in self.tablets
            if _fell(t.score) and (t.flagged.change is None or _rose(t.flagged))
        ]

    @property
    def regressed(self) -> bool:
        """Whether the change made something worse: a Violation is new (one
        more of its kind than before; a Move is not new), or a Tablet's score
        fell while it flags more. What ``moses compare`` exits 1 on."""
        return bool(self.new or self.worse_tablets)

    def to_dict(self) -> dict:
        return {
            "comparable": self.comparable,
            "reasons": self.reasons,
            "score": self.score.to_dict(),
            "held_score": self.held_score.to_dict(),
            "strict_score": self.strict_score.to_dict(),
            "tablets": [t.to_dict() for t in self.tablets],
            "new": [v.to_dict() for v in self.new],
            "fixed": [v.to_dict() for v in self.fixed],
            "moved": [{"before": b.to_dict(), "after": a.to_dict()} for b, a in self.moved],
            "persisting": [v.to_dict() for v in self.persisting],
            "suppressed": [v.to_dict() for v in self.suppressed],
        }

    def render(self) -> str:
        """A short plain-text account: comparability, the Scores (the HeldScore
        among them), the Tablets that moved, and the new, fixed, moved and
        newly suppressed Violations."""
        lines = []
        if not self.comparable:
            lines.append("NOT COMPARABLE: " + "; ".join(self.reasons))
        lines.append(
            f"Score {_moved(self.score)}   held {_moved(self.held_score)}   strict {_moved(self.strict_score)}"
        )
        for t in self.tablets:
            if t.score.change or t.flagged_share.change or t.population.change:
                lines.append(
                    f"  {t.name}: {_moved(t.score)} · flagged {_moved(t.flagged)} of "
                    f"{_moved(t.population)} {t.unit or ''}".rstrip()
                )
        sections = (
            ("New", [_where(v) for v in self.new]),
            ("Fixed", [_where(v) for v in self.fixed]),
            ("Moved", [f"{_where(b)} -> {_location(a)}" for b, a in self.moved]),
            ("Newly suppressed", [_where(v) for v in self.suppressed]),
        )
        for title, entries in sections:
            lines.append(f"{title}: {len(entries)}")
            lines.extend(f"  {entry}" for entry in entries)
        lines.append(f"Persisting: {len(self.persisting)}")
        return "\n".join(lines) + "\n"


def compare(before: VerdictSource, after: VerdictSource) -> Delta:
    """The Delta from ``before`` to ``after``; each is a Verdict, a saved
    Verdict's dict, or the path of a saved Verdict's JSON."""
    old, new = _verdict(before), _verdict(after)
    counted_before = {v.fingerprint for v in old.violations if not v.suppressed}
    suppressed_before = {v.fingerprint for v in old.violations if v.suppressed}
    present_after = {v.fingerprint for v in new.violations}
    counted_after = [v for v in new.violations if not v.suppressed]
    moved, appeared, gone = _pair_moves(
        new=[v for v in counted_after if v.fingerprint not in counted_before],
        fixed=[v for v in old.violations if not v.suppressed and v.fingerprint not in present_after],
    )
    reasons = _incomparable(old, new)
    held = _held_scores(old, new) if _held_trusted(old, reasons) else {}
    return Delta(
        comparable=not reasons,
        reasons=reasons,
        score=Movement(old.score, new.score),
        held_score=Movement(old.score, _held_mean(held)),
        strict_score=Movement(old.strict_score, new.strict_score),
        tablets=_tablets(old, new, held),
        new=appeared,
        fixed=gone,
        moved=moved,
        persisting=[v for v in counted_after if v.fingerprint in counted_before],
        suppressed=[v for v in new.violations if v.suppressed and v.fingerprint not in suppressed_before],
    )


def _pair_moves(
    new: list[Violation], fixed: list[Violation]
) -> tuple[list[tuple[Violation, Violation]], list[Violation], list[Violation]]:
    """The Moves among ``new`` and ``fixed`` (module docstring), and the
    ``new`` and ``fixed`` left unpaired, each in its given order."""
    moved: list[tuple[Violation, Violation]] = []
    for same_file in (True, False):
        moved += _pairs(fixed, new, same_file)
        paired = {id(v) for pair in moved for v in pair}
        new = [v for v in new if id(v) not in paired]
        fixed = [v for v in fixed if id(v) not in paired]
    return sorted(moved, key=lambda pair: _place(pair[0])), new, fixed


def _pairs(fixed: list[Violation], new: list[Violation], same_file: bool) -> list[tuple[Violation, Violation]]:
    """Each of ``fixed``, in (file, line) order, with the first unpaired of
    ``new`` of its kind (and in its file, when ``same_file``)."""

    def kind(v: Violation) -> tuple:
        return (v.commandment, v.reason, v.file if same_file else None)

    waiting: dict[tuple, list[Violation]] = defaultdict(list)
    for v in sorted(new, key=_place):
        waiting[kind(v)].append(v)
    return [(v, waiting[kind(v)].pop(0)) for v in sorted(fixed, key=_place) if waiting[kind(v)]]


def _place(v: Violation) -> tuple:
    """Where ``v`` is, as a total order: ties fall to its Fingerprint."""
    return (v.file, v.line, v.column or 0, v.end_line, v.fingerprint)


def _verdict(source: VerdictSource) -> Verdict:
    """``source`` as a Verdict, read as it would be saved: a Verdict judged
    now and the same Verdict read back from its JSON compare alike."""
    if isinstance(source, Verdict):
        return Verdict.from_dict(source.to_dict())
    if isinstance(source, dict):
        return Verdict.from_dict(source)
    path = Path(source)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"{path}: not a saved Verdict: {error}") from error
    try:
        return Verdict.from_dict(data)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"{path}: not a saved Verdict: {type(error).__name__} {error}") from error


def _incomparable(old: Verdict, new: Verdict) -> list[str]:
    reasons = []
    checks = (
        ("Moses version", ("tool_version",)),
        ("Benchmark", ("benchmark", "signature")),
        ("configuration (sha256 of [tool.moses])", ("config", "sha256")),
        ("judged scope", ("scope",)),
    )
    for what, keys in checks:
        before, after = _meta(old, keys), _meta(new, keys)
        if before != after:
            reasons.append(f"{what} differs: {_short(before)} -> {_short(after)}")
    enabled_before = {row["number"] for row in old.commandments}
    enabled_after = {row["number"] for row in new.commandments}
    if enabled_before != enabled_after:
        changes = [f"+#{n}" for n in sorted(enabled_after - enabled_before)]
        changes += [f"-#{n}" for n in sorted(enabled_before - enabled_after)]
        reasons.append("enabled Commandments differ: " + ", ".join(changes))
    return reasons


def _meta(verdict: Verdict, keys: tuple[str, ...]):
    value = verdict.meta
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _short(value) -> str:
    """A digest shortened to be told apart; anything else as it is."""
    if isinstance(value, str) and len(value) == 64:
        return value[:12] + "…"
    return repr(value)


def _held_trusted(old: Verdict, reasons: list[str]) -> bool:
    """Whether a HeldScore of ``old`` means anything: the Verdicts are
    comparable, and ``old`` was scored on the Benchmark the HeldScore uses."""
    return not reasons and _meta(old, ("benchmark", "signature")) == load_benchmark().signature


def _held_scores(old: Verdict, new: Verdict) -> dict[str, float | None]:
    """Each Tablet measured in ``new``, by name: its held score, unrounded.
    Empty when the two Verdicts did not measure the same Tablets: the held
    mean and the before Score would then average different Tablets."""
    if _measured(old) != _measured(new):
        return {}
    benchmark = load_benchmark()
    before = {t.name: t for t in old.tablets}
    return {t.name: _held_score(before.get(t.name), t, benchmark) for t in new.tablets if t.status == "measured"}


def _measured(verdict: Verdict) -> set[str]:
    return {t.name for t in verdict.tablets if t.status == "measured"}


def _held_score(before: TabletResult | None, after: TabletResult, benchmark: Benchmark) -> float | None:
    """``after``'s flagged amount over ``before``'s population, scored on the
    Tablet's Benchmark curve; ``None`` when either side does not say it, in
    the same unit, or ``before``'s population is empty. Code grown in flagged
    parts can flag more than ``before`` held: the share is then above 1, and
    scores as everything flagged."""
    old = (before and before.population) or {}
    new = after.population or {}
    if not old.get("size") or new.get("flagged") is None or old.get("unit") != new.get("unit"):
        return None
    return score_from_share(new["flagged"] / old["size"], benchmark.tablet(after.name))


def _held_mean(held: dict[str, float | None]) -> float | None:
    """The HeldScore: the mean of the held scores of the measured Tablets, as
    the Score is theirs, rounded as a saved Verdict rounds its Score; ``None``
    when any of them is not given, or none is."""
    scores = list(held.values())
    if not scores or None in scores:
        return None
    return round(sum(scores) / len(scores), 2)


def _tablets(old: Verdict, new: Verdict, held: dict[str, float | None]) -> list[TabletMovement]:
    before = {t.name: t for t in old.tablets}
    after = {t.name: t for t in new.tablets}
    names = [t.name for t in old.tablets] + [t.name for t in new.tablets if t.name not in before]
    return [_tablet_movement(name, before.get(name), after.get(name), held.get(name)) for name in names]


def _tablet_movement(
    name: str, before: TabletResult | None, after: TabletResult | None, held: float | None
) -> TabletMovement:
    """How the Tablet ``name`` moved; a side without it (disabled) is ``None``.
    ``held`` is its held score, rounded here as a saved Tablet score is."""
    old_population = (before and before.population) or {}
    new_population = (after and after.population) or {}
    return TabletMovement(
        name=name,
        score=Movement(getattr(before, "score", None), getattr(after, "score", None)),
        strict_score=Movement(getattr(before, "strict_score", None), getattr(after, "strict_score", None)),
        flagged_share=Movement(getattr(before, "flagged_share", None), getattr(after, "flagged_share", None)),
        population=Movement(old_population.get("size"), new_population.get("size")),
        flagged=Movement(old_population.get("flagged"), new_population.get("flagged")),
        unit=new_population.get("unit") or old_population.get("unit"),
        held_score=None if held is None else round(held, 2),
    )


def _fell(movement: Movement) -> bool:
    """Whether the number fell, read at two decimals; never when either side
    is missing."""
    return movement.change is not None and round(movement.after, 2) < round(movement.before, 2)


def _rose(movement: Movement) -> bool:
    """Whether the number rose, read at two decimals; never when either side
    is missing."""
    return movement.change is not None and round(movement.after, 2) > round(movement.before, 2)


def _moved(movement: Movement) -> str:
    def shown(value):
        return "—" if value is None else f"{value:g}"

    if movement.change is None or movement.change == 0:
        return f"{shown(movement.before)} -> {shown(movement.after)}"
    return f"{shown(movement.before)} -> {shown(movement.after)} ({movement.change:+g})"


def _where(v: Violation) -> str:
    return f"#{v.commandment} {v.reason} {_location(v)}"


def _location(v: Violation) -> str:
    span = f"{v.line}" if v.line == v.end_line else f"{v.line}-{v.end_line}"
    return f"{v.file}:{span}" + (f" ({v.symbol})" if v.symbol else "")
