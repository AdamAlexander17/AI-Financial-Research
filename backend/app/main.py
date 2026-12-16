from fastapi import FastAPI
from app.api import auth, health
from app.core.config import settings

# create FastAPI app instance with title from settings
app = FastAPI(title=settings.app_name)

# adding routers to the FastAPI app
app.include_router(health.router)
app.include_router(auth.router)
