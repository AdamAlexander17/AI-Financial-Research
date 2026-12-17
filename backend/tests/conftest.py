# 1. Imports
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app

# 2. Test database: asli database ke naam ke aage "_test"
TEST_DATABASE_URL = settings.database_url + "_test"
test_engine = create_engine(TEST_DATABASE_URL)
TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False)


# 3. Client fixture: har test ko saaf database aur ek test client deta hai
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


# 4. DB session fixture: service aur repository ke tests ke liye
@pytest.fixture
def db_session():
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)

    db = TestSessionLocal()
    yield db
    db.close()