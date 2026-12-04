import os
import time

import pytest


@pytest.fixture(autouse=True)
def _keep_the_time_zone():
    """`python -m factors` sets the process's time zone to the market's; a test that runs it
    leaves the next test the zone it found."""
    old = os.environ.get("TZ")
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()
