# Share the real-database fixture with every integration test module.
from tests.integration.test_business_api import db  # noqa: F401
