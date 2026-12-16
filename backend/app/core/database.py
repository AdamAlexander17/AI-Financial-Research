from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


# we are creating connection engine for the database using SQLAlchemy
engine = create_engine(settings.database_url)

# it creates a session for every request to the database
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


# Base class for all the models to inherit from and every model who will inherit from it will be mapped to a database table
class Base(DeclarativeBase):
    pass


# Dependency to get the database session and close it after use
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

