import os
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))
os.environ["no_proxy"] = os.environ["NO_PROXY"] = "127.0.0.1,localhost"


@pytest.fixture
def site():
    import testsite
    testsite.Handler.log_rows.clear()
    testsite.Handler.last_burst[0] = 0.0
    srv, base = testsite.start()
    yield base, testsite.Handler.log_rows
    srv.shutdown()
