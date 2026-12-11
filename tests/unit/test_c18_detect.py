"""#18 flags a handler that makes a failure disappear: the caller carries on
as if nothing happened, and nobody finds out why the data is wrong."""

from __future__ import annotations

import pytest

from moses.commandments.c18_empty_catch import NoEmptyCatch
from moses.engine import run


def _found(make_codebase, source):
    codebase = make_codebase({"a.py": source})
    return NoEmptyCatch().detect(codebase, NoEmptyCatch.RuleConfig())


@pytest.mark.parametrize(
    "handler, reason",
    [
        ("except KeyError:\n        pass", "empty_handler"),
        ("except KeyError:\n        ...", "empty_handler"),
        ("except KeyError as error:\n        logger.warning('bad %s', error)", "only_logs"),
        ("except KeyError:\n        print('bad')", "only_logs"),
        ("except KeyError:\n        return 0", "returns_default"),
        ("except KeyError:\n        return -1", "returns_default"),
        ("except KeyError:\n        return ''", "returns_default"),
        ("except KeyError:\n        log.error('bad')\n        return []", "returns_default"),
        ("except KeyError:\n        return {}", "returns_default"),
        ("except Exception:\n        return None", "broad_no_reraise"),
        ("except Exception as error:\n        log.error(error)\n        cleanup()", "broad_no_reraise"),
        ("except Exception:\n        cleanup()", "broad_no_reraise"),
        ("except:\n        cleanup()", "broad_no_reraise"),
        ("except (ValueError, BaseException):\n        cleanup()", "broad_no_reraise"),
    ],
)
def test_a_handler_that_swallows_the_failure_is_flagged(make_codebase, handler, reason):
    source = f"def load(d):\n    try:\n        return d['k']\n    {handler}\n"
    (violation,) = _found(make_codebase, source)
    assert (violation.reason, violation.symbol, violation.line) == (reason, "load", 4)
    assert violation.end_line == 3 + len(handler.splitlines())


@pytest.mark.parametrize(
    "handler",
    [
        "except KeyError:\n        raise",
        "except KeyError as error:\n        raise LookupError('k') from error",
        "except Exception:\n        cleanup()\n        raise",
        "except KeyError:\n        value = compute()\n        return value",
        "except KeyError:\n        return fallback(d)",
        # None and False are answers the caller can tell from a value
        "except KeyError:\n        return None",
        "except OSError:\n        return False",
        "except KeyError:\n        log.debug('missing')\n        return None",
        # a broad handler that hands the failure on, or ends the program
        "except Exception as error:\n        errors.append(error)",
        "except Exception as error:\n        self.failure = error",
        "except Exception:\n        log.error('fatal')\n        sys.exit(2)",
        "except KeyError:\n        return [d]",
        "except OSError:\n        retries += 1",
    ],
)
def test_a_handler_that_deals_with_the_failure_is_not(make_codebase, handler):
    source = f"def load(d):\n    try:\n        return d['k']\n    {handler}\n"
    assert _found(make_codebase, source) == []


def test_a_raise_inside_a_nested_function_does_not_count_as_re_raising(make_codebase):
    source = """
        def load(d):
            try:
                return d['k']
            except Exception:
                def later():
                    raise ValueError
                schedule(later)
    """
    (violation,) = _found(make_codebase, source)
    assert violation.reason == "broad_no_reraise"


def test_handlers_at_module_level_and_in_methods_are_named(make_codebase):
    source = """
        try:
            import fast
        except ImportError:
            pass

        class Store:
            def get(self, k):
                try:
                    return self.d[k]
                except KeyError:
                    pass
    """
    found = _found(make_codebase, source)
    assert [(v.symbol, v.line) for v in found] == [("", 3), ("Store.get", 10)]


def test_no_parsable_file_is_not_measured(make_codebase):
    assert _found(make_codebase, "def broken(:\n") is None
    assert _found(make_codebase, "X = 1\n") == []


def test_the_verdict_carries_the_error_handling_tablet(tmp_path):
    source = "def load(d):\n    try:\n        return d['k']\n    except KeyError:\n        pass\n"
    (tmp_path / "a.py").write_text(source, encoding="utf-8")
    tablets = {tablet.name: tablet for tablet in run(tmp_path).tablets}
    # the handler's `pass`, of four statements
    assert tablets["ErrorHandling"].flagged_share == pytest.approx(0.25)
    assert 18 in [row["number"] for row in tablets["ErrorHandling"].commandments]
