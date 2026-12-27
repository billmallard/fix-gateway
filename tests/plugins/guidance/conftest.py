"""Every mode test runs at both inner-loop levels (ATTKEYS1;
doc/flight_guidance.md 3.6.3): the stand-in flying the targets with its own
law, and the stand-in flying the guidance computer's pitch and bank on
ILPCMD and ILRCMD."""

import pytest

from fixgw.inner_loop import ATTITUDE, TARGET


@pytest.fixture(params=(TARGET, ATTITUDE))
def level(request):
    """The stand-in's level: each test that flies a mode takes it."""
    return request.param
