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
