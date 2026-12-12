"""Moses — a code quality oracle for Python.

The library surface is two calls::

    verdict = moses.judge("path/to/repo")   # configuration discovered from the repo
    delta = moses.compare(before, verdict)  # what changed between two Verdicts
"""

__version__ = "0.1.0"

from .compare import Delta, compare  # noqa: E402 - modules below import __version__
from .config import Config  # noqa: E402
from .engine import judge  # noqa: E402
from .models import Verdict  # noqa: E402

__all__ = ["Config", "Delta", "Verdict", "compare", "judge"]
