# 1. Imports
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from qdrant_client import QdrantClient
from app.integrations import vector_store_client

# 2. Test database: the real database name with "_test" added
TEST_DATABASE_URL = settings.database_url + "_test"
test_engine = create_engine(TEST_DATABASE_URL)
TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False)


# 3. Client fixture: gives every test a clean database and a test client
@pytest.fixture
def client():
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


# 4. DB session fixture: for service and repository tests
@pytest.fixture
def db_session():
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)

    db = TestSessionLocal()
    yield db   
    db.close()

# 5. Vector store fixture: a new, empty Qdrant in memory for every test (no Docker needed)
@pytest.fixture
def vector_store(monkeypatch):
    monkeypatch.setattr(settings, "qdrant_url", ":memory:")
    client = QdrantClient(":memory:")
    monkeypatch.setattr(vector_store_client, "_client", client)
    yield client
    client.close()

# 6. Tracing is always off in tests: no test may send anything to LangSmith,
#    even when .env turns tracing on for development. "autouse" means every
#    test gets this fixture without asking for it.
@pytest.fixture(autouse=True)
def tracing_off(monkeypatch):
    monkeypatch.setattr(settings, "langsmith_tracing", False)


# 6b. No test may reach the real web search. A report asks for one (the industry
#     section), and .env holds a real key for development. Without a key the search
#     client refuses before any request is sent. A test that needs a search sets a
#     FAKE one with monkeypatch.
@pytest.fixture(autouse=True)
def no_real_web_search(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "")


# 7. No test may ask the real market data for an exchange rate. Without this, every
#    test with a company in two currencies would call Yahoo. By default there is
#    "no rate"; a test that needs one sets its own FAKE rate with monkeypatch.
@pytest.fixture(autouse=True)
def no_real_exchange_rate(monkeypatch):
    from app.integrations import market_data_client

    def no_rate(from_currency, to_currency):
        raise market_data_client.MarketDataError("No exchange rate in tests")

    monkeypatch.setattr(market_data_client, "get_exchange_rate", no_rate)

    #    the same for the average rates of past years (see company_service 5f)
    def no_average_rates(from_currency, to_currency, year_ends):
        raise market_data_client.MarketDataError("No average exchange rates in tests")

    monkeypatch.setattr(market_data_client, "get_average_rates", no_average_rates)
