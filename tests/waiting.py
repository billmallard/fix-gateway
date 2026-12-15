"""Wait for a condition instead of sleeping a fixed time.

A test that sleeps a fixed time for a plugin thread or socket to catch up is
slow when the machine is fast and flaky when it is slow (AER-7009, CIFAST2).
wait_until polls the condition and returns as soon as it holds, so a fast
machine pays almost nothing and a loaded CI runner gets the whole timeout.

A sleep that IS the behaviour under test (a timeout, a staleness age, a
"nothing arrives" window) is not a wait for a condition; keep it as a sleep
with a comment saying so.
"""

import inspect
import time

# Bound at import, so a test that monkeypatches time.sleep or time.monotonic
# (gpsd's lifecycle tests do) does not also stall or freeze the wait.
_sleep = time.sleep
_monotonic = time.monotonic


def _describe(condition):
    """The condition's source line, for the timeout message."""
    try:
        return inspect.getsource(condition).strip()
    except (OSError, TypeError):
        return repr(condition)


def wait_until(condition, timeout=5.0, interval=0.005, message=None):
    """Poll condition() until it is truthy; return its value.

    Raise AssertionError if it is still falsy after timeout seconds, naming
    what was being waited for (message, or the condition's source line).
    The condition is checked once more at the deadline, so a slow last poll
    is not reported as a timeout.
    """
    deadline = _monotonic() + timeout
    while True:
        value = condition()
        if value:
            return value
        if _monotonic() >= deadline:
            break
        _sleep(interval)
    raise AssertionError(
        "timed out after {:g} s waiting for: {}".format(
            timeout, message or _describe(condition)
        )
    )
