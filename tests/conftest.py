"""The default suite is offline and never depends on local .env secrets."""

import os

# Set before collection, including imports of app.main and settings consumers.
os.environ["STORAGE_BACKEND"] = "json"
os.environ["DATABASE_MODEL"] = "hus"
os.environ["DATABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["GEMINI_API_KEYS_FILE"] = ""
os.environ["GEMINI_API_KEYS"] = ""
os.environ["RECOMMENDATION_LLM_ENABLED"] = "false"
os.environ["HUS_RAG_LLM_ENABLED"] = "false"
os.environ["HUS_WARMUP_ON_STARTUP"] = "false"
os.environ['APP_ENV'] = 'test'
os.environ['AUTH_TOKEN_PEPPER'] = 'synthetic-offline-server-secret-at-least-32-characters'
os.environ['EMAIL_BACKEND'] = 'fake'
os.environ['PUBLIC_BASE_URL'] = 'http://127.0.0.1:8000'
os.environ['AUTH_ALLOWED_ORIGINS'] = 'http://127.0.0.1:8000'

import httpx
import pytest

from app.config import get_settings


@pytest.fixture
def fake_accounts(monkeypatch):
    from tests.support.system_auth import SyntheticAccounts
    return SyntheticAccounts(monkeypatch)


@pytest.fixture
def verified_client(fake_accounts):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app, base_url='http://127.0.0.1:8000') as client:
        client.headers['origin'] = 'http://127.0.0.1:8000'
        fake_accounts.issue(client)
        yield client


@pytest.fixture(autouse=True)
def admin_database_isolation(request, monkeypatch, tmp_path):
    from tests.support import admin_database
    name = request.path.name
    selected = name.startswith('test_admin_') or name in {
        'test_document_review.py',
        'test_curriculum_revisions.py',
        'test_document_quality_gate.py',
        'test_document_review_git_sync.py',
        'test_auto_sync_on_startup.py',
    }
    if not selected:
        yield
        return

    # Isolate DEFAULT_REVIEWS_FILE for admin API tests so post-commit export never mutates tracked file
    if name.startswith('test_admin_'):
        import app.crawler.document_review_service as drs
        if drs.DEFAULT_REVIEWS_FILE.is_file():
            test_reviews = tmp_path / "admin_test_reviews.json"
            test_reviews.write_text(drs.DEFAULT_REVIEWS_FILE.read_text(encoding="utf-8"), encoding="utf-8")
            monkeypatch.setattr(drs, "DEFAULT_REVIEWS_FILE", test_reviews)

    if not request.node.get_closest_marker('hus_postgres'):
        yield
        return
    from sqlalchemy import create_engine
    engine = create_engine(admin_database.admin_test_url())
    with engine.connect() as conn:
        transaction = conn.begin()
        admin_database.ensure_test_admin_account(conn)
        admin_database._active = admin_database.TransactionEngine(conn)
        try:
            yield
        finally:
            admin_database._active = None
            transaction.rollback()
    engine.dispose()


@pytest.fixture(autouse=True)
def isolated_runtime(monkeypatch, catalog_root, profiles_path):
    monkeypatch.setattr("app.catalog.DATA_ROOT", catalog_root)
    monkeypatch.setattr("app.profiles.PROFILES_PATH", profiles_path)
    monkeypatch.setattr("app.config.load_dotenv", lambda *_args, **_kwargs: False)
    monkeypatch.setenv("STORAGE_BACKEND", "json")
    monkeypatch.setenv("DATABASE_MODEL", "hus")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEYS_FILE", "")
    monkeypatch.setenv("GEMINI_API_KEYS", "")
    monkeypatch.setenv("RECOMMENDATION_LLM_ENABLED", "false")
    monkeypatch.setenv("HUS_RAG_LLM_ENABLED", "false")
    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "false")
    for env_key in (
        "HUS_LLM_ENABLED",
        "HUS_LLM_AUTO",
        "HUS_LLM_INTENT_ENABLED",
        "HUS_LLM_API_KEY",
        "HUS_LLM_BASE_URL",
        "HUS_LLM_MODEL",
    ):
        monkeypatch.delenv(env_key, raising=False)
    get_settings.cache_clear()
    from app.auth.settings import settings as get_auth_settings
    get_auth_settings.cache_clear()
    network_attempts = []

    def blocked_network(*args, **kwargs):
        network_attempts.append("sync")
        raise AssertionError("Real outbound HTTP is forbidden in tests; mock the provider")

    async def blocked_async_network(*args, **kwargs):
        network_attempts.append("async")
        raise AssertionError("Real outbound HTTP is forbidden in tests; mock the provider")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked_network)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked_async_network)
    yield
    get_settings.cache_clear()
    get_auth_settings.cache_clear()
    assert not network_attempts, (
        "A test attempted outbound HTTP, even if fallback swallowed the error"
    )


@pytest.fixture(scope="session")
def catalog_root(tmp_path_factory):
    from tests.support.catalog_fixtures import create_catalog_fixture

    root, _ = create_catalog_fixture(tmp_path_factory.mktemp("offline_catalogs"))
    return root


@pytest.fixture(scope="session")
def profiles_path(catalog_root):
    return catalog_root.parent / "demo_profiles.json"


@pytest.fixture
def toy_catalog():
    from tests.support.catalog_fixtures import get_toy_catalog

    return get_toy_catalog()


def pytest_addoption(parser):
    parser.addoption(
        "--full-catalog-root",
        type=str,
        default=None,
        help="Explicit root for legacy four-catalog files or HUS PDF expectations",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--full-catalog-root") is None:
        skip = pytest.mark.skip(reason="Full source acceptance requires --full-catalog-root")
        for item in items:
            if "full_catalog_acceptance" in item.keywords:
                item.add_marker(skip)


@pytest.fixture
def full_catalog_root(request):
    from pathlib import Path

    value = request.config.getoption("--full-catalog-root")
    if value is None:
        pytest.skip("Full source acceptance requires --full-catalog-root")
    root = Path(value).resolve()
    if not root.is_dir():
        pytest.fail(f"Explicit full catalog root does not exist: {root}")
    return root


@pytest.fixture
def toy_catalog_without_credit_frame(monkeypatch):
    """Lift the term credit frame for synthetic programmes of only a few dozen credits.

    Their total/8 frame (at most 5 credits) would hide the behaviour under test; the frame
    itself is covered in tests/recommendations/test_regulation_3626.py.
    """
    from app.services import recommendation_service

    monkeypatch.setattr(recommendation_service, "main_term_credit_frame", lambda _total: (0, 30))
