"""The base class every Commandment implements."""

from __future__ import annotations

from abc import ABC
from typing import ClassVar


class Commandment(ABC):
    """Every rule subclasses this. Set ``number``, ``name``, ``RuleConfig``;
    implement ``detect``. The engine threads the rule's RuleConfig in."""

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
        if cls.detect is Commandment.detect:
            raise TypeError(f"{cls.__name__} must implement detect")

    def detect(self, codebase, config):
        """Every Violation in ``codebase``.

        A list, even an empty one, means the Commandment measured the code;
        ``None`` means there was nothing to look at. Each Violation names a file
        of ``codebase`` and spans the evidence of the smell — for an
        over-budget function, from its ``def`` line to its last line.
        """
        raise NotImplementedError
