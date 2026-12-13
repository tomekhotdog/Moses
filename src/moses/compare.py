"""Compare two Verdicts: what a change did, and whether the two Verdicts can
be compared at all.

Violations are matched by Fingerprint. ``new``, ``fixed`` and
``persisting`` speak of the Violations the Score counts (unsuppressed):

- ``new``: counted after, and not counted before (absent, or suppressed);
- ``fixed``: counted before and absent after;
- ``persisting``: counted on both sides;
- ``suppressed``: suppressed after and not before. Suppressing a Violation
  is never fixing it: it leaves ``new`` and ``fixed`` alone and moves
  ``score``, not ``strict_score``.

A suppressed Violation that stays suppressed, or that goes away, is in no
list; the strict Score shows it.

A Fingerprint names the Violation's enclosing symbol and its ordinal among
the Violations of one key (``models.fingerprinted``): code inserted above
moves nothing, but a renamed function's Violations are fixed under the old
name and new under the new one.

Two Verdicts are comparable when the same Moses, against the same Benchmark,
ran the same Commandments under the same configuration over the same scope;
``reasons`` names each difference. A Delta of incomparable Verdicts is still
computed: what it says is not to be trusted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

from .models import TabletResult, Verdict, Violation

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

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "score": self.score.to_dict(),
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
    strict_score: Movement
    tablets: list[TabletMovement]
    new: list[Violation]
    fixed: list[Violation]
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
        """Whether the change made something worse: a Violation is new, or a
        Tablet's score fell while it flags more. What ``moses compare`` exits
        1 on."""
        return bool(self.new or self.worse_tablets)

    def to_dict(self) -> dict:
        return {
            "comparable": self.comparable,
            "reasons": self.reasons,
            "score": self.score.to_dict(),
            "strict_score": self.strict_score.to_dict(),
            "tablets": [t.to_dict() for t in self.tablets],
            "new": [v.to_dict() for v in self.new],
            "fixed": [v.to_dict() for v in self.fixed],
            "persisting": [v.to_dict() for v in self.persisting],
            "suppressed": [v.to_dict() for v in self.suppressed],
        }

    def render(self) -> str:
        """A short plain-text account: comparability, the Scores, the Tablets
        that moved, and the new, fixed and newly suppressed Violations."""
        lines = []
        if not self.comparable:
            lines.append("NOT COMPARABLE: " + "; ".join(self.reasons))
        lines.append(f"Score {_moved(self.score)}   strict {_moved(self.strict_score)}")
        for t in self.tablets:
            if t.score.change or t.flagged_share.change or t.population.change:
                lines.append(
                    f"  {t.name}: {_moved(t.score)} · flagged {_moved(t.flagged)} of "
                    f"{_moved(t.population)} {t.unit or ''}".rstrip()
                )
        for title, found in (("New", self.new), ("Fixed", self.fixed), ("Newly suppressed", self.suppressed)):
            lines.append(f"{title}: {len(found)}")
            lines.extend(f"  {_where(v)}" for v in found)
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
    return Delta(
        comparable=not (reasons := _incomparable(old, new)),
        reasons=reasons,
        score=Movement(old.score, new.score),
        strict_score=Movement(old.strict_score, new.strict_score),
        tablets=_tablets(old, new),
        new=[v for v in counted_after if v.fingerprint not in counted_before],
        fixed=[v for v in old.violations if not v.suppressed and v.fingerprint not in present_after],
        persisting=[v for v in counted_after if v.fingerprint in counted_before],
        suppressed=[v for v in new.violations if v.suppressed and v.fingerprint not in suppressed_before],
    )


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


def _tablets(old: Verdict, new: Verdict) -> list[TabletMovement]:
    before = {t.name: t for t in old.tablets}
    after = {t.name: t for t in new.tablets}
    names = [t.name for t in old.tablets] + [t.name for t in new.tablets if t.name not in before]
    return [_tablet_movement(name, before.get(name), after.get(name)) for name in names]


def _tablet_movement(name: str, before: TabletResult | None, after: TabletResult | None) -> TabletMovement:
    """How the Tablet ``name`` moved; a side without it (disabled) is ``None``."""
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
    span = f"{v.line}" if v.line == v.end_line else f"{v.line}-{v.end_line}"
    return f"#{v.commandment} {v.reason} {v.file}:{span}" + (f" ({v.symbol})" if v.symbol else "")
