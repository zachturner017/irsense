import pytest

from irsense import cache


@pytest.fixture
def fresh_caches():
    """Start from empty stage caches (tests that count hits or time cold stages)."""
    cache.clear_all()
    yield
    cache.clear_all()
