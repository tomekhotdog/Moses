"""Base class and helpers shared across Commandment implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from ..models import CommandmentResult

# Returned by ``detect`` on a rule not yet moved to Score v3. Removed, with
# ``evaluate``, when the last rule has moved.
UNMIGRATED = object()


class Commandment(ABC):
    """Every rule subclasses this. Set ``number``, ``name``, ``RuleConfig``;
    implement ``evaluate``. The engine threads the rule's RuleConfig in and
    stamps the authoritative Weight onto the result afterwards — rules never
    know their own weight."""

    number: ClassVar[int]
    name: ClassVar[str]
    RuleConfig: ClassVar[type]

    def __init_subclass__(cls, **kwargs) -> None:
        # The ClassVar annotations above are hints only; enforce the contract
        # at class-definition time so a malformed rule fails at import, not
        # deep inside engine.run().
        super().__init_subclass__(**kwargs)
        for attr, kind in (("number", int), ("name", str), ("RuleConfig", type)):
            value = getattr(cls, attr, None)
            if not isinstance(value, kind):
                raise TypeError(f"{cls.__name__} must define {attr!r} as a {kind.__name__}")
        if cls.evaluate is Commandment.evaluate and cls.detect is Commandment.detect:
            raise TypeError(f"{cls.__name__} must implement evaluate or detect")

    def evaluate(self, codebase, config) -> CommandmentResult:
        """The v2 result. A Commandment minted for Score v3 has none: it only
        detects, and the v2 engine never runs it."""
        return self.not_measured()

    def detect(self, codebase, config):
        """Every Violation in ``codebase``.

        A list, even an empty one, means the Commandment measured the code;
        ``None`` means there was nothing to look at. Each Violation names a file
        of ``codebase`` and spans the whole unit judged — for a function, from
        its ``def`` line to its last line.

        Until Budgets are set from the Benchmark, a rule flags what its
        ``evaluate`` lists unless the design changed the rule for Score v3 (its
        module docstring then says how): the RuleConfig field that decides it
        (mostly ``violation_threshold``) is the provisional Budget, and the
        ``*_budget`` fields are parameters of the retiring score curve.
        """
        return UNMIGRATED

    def not_measured(self) -> CommandmentResult:
        """Early-exit result when the rule's population is empty."""
        return CommandmentResult(number=self.number, name=self.name)


def not_measured(number: int, name: str) -> CommandmentResult:
    """Placeholder for an unimplemented or disabled Commandment."""
    return CommandmentResult(number=number, name=name)
