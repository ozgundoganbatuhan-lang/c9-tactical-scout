import pytest

from scout.store import Store
from scout.synthetic import build_demo_cache, build_dataset


@pytest.fixture(scope="session")
def demo_cache(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    build_demo_cache(d, log=lambda *a, **k: None)
    return d


@pytest.fixture(scope="session")
def store(demo_cache):
    return Store(demo_cache)


@pytest.fixture(scope="session")
def raw_data(tmp_path_factory):
    return build_dataset(tmp_path_factory.mktemp("raw"))
