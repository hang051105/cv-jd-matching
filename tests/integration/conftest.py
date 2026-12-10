import os

import pytest


@pytest.fixture
def mongo_uri():
    if os.environ.get("RUN_MONGO_INTEGRATION") != "1":
        pytest.skip("Set RUN_MONGO_INTEGRATION=1 and TEST_MONGO_URI to opt into real MongoDB tests")
    uri = os.environ.get("TEST_MONGO_URI")
    if not uri:
        pytest.fail("TEST_MONGO_URI is required; tests never fall back to application MONGO_URI")
    return uri
