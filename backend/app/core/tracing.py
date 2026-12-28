# This file turns LangSmith tracing on or off.
# With tracing on, every step of a graph run is sent to LangSmith, where it can be
# looked at: which node ran, what the LLM was sent and what it answered.

# 1. Imports
from langchain_core.tracers.langchain import LangChainTracer
from langsmith import Client

from app.core.config import settings

# 2. One LangSmith client for the whole app, made on first use
_client = None


# 3. Is tracing on? Three locks: the switch, a key, and never outside development.
def tracing_is_on() -> bool:
    if not settings.langsmith_tracing:
        return False
    if not settings.langsmith_api_key:
        return False
    return settings.environment == "development"


# 4. The callbacks for one graph run: a tracer when tracing is on, nothing when off
def tracing_callbacks() -> list:
    global _client
    if not tracing_is_on():
        return []

    if _client is None:
        _client = Client(api_key=settings.langsmith_api_key)
    return [LangChainTracer(project_name=settings.langsmith_project, client=_client)]
