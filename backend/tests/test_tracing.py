# Tests for the LangSmith switch.
# Nothing is sent anywhere: the LangSmith client is a FAKE (tests only).
from decimal import Decimal

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.tracers.langchain import LangChainTracer

from app.agents import report_graph
from app.core import tracing
from app.core.config import settings
from app.integrations import llm_client
from app.services import report_material_service
from app.services.report_material_service import KEY_DATA
from tests.test_usage import create_test_user


# 1. FAKE LangSmith client: it only remembers the key it was made with
class FakeClient:
    made = []

    def __init__(self, api_key=None):
        self.api_key = api_key
        FakeClient.made.append(self)


@pytest.fixture
def fake_langsmith(monkeypatch):
    FakeClient.made = []
    monkeypatch.setattr(tracing, "Client", FakeClient)
    monkeypatch.setattr(tracing, "_client", None)
    return FakeClient


def turn_on(monkeypatch, key="test-key", environment="development"):
    monkeypatch.setattr(settings, "langsmith_tracing", True)
    monkeypatch.setattr(settings, "langsmith_api_key", key)
    monkeypatch.setattr(settings, "environment", environment)


# 2. The three locks
def test_tracing_is_off_in_every_test_by_default():
    # conftest turns it off, whatever .env says
    assert settings.langsmith_tracing is False
    assert tracing.tracing_is_on() is False
    assert tracing.tracing_callbacks() == []


def test_tracing_is_on_with_switch_key_and_development(monkeypatch):
    turn_on(monkeypatch)
    assert tracing.tracing_is_on() is True


def test_no_tracing_without_a_key(monkeypatch):
    turn_on(monkeypatch, key="")
    assert tracing.tracing_is_on() is False


def test_no_tracing_outside_development(monkeypatch):
    turn_on(monkeypatch, environment="production")
    assert tracing.tracing_is_on() is False
    assert tracing.tracing_callbacks() == []


# 3. The callbacks
def test_no_client_is_made_while_tracing_is_off(fake_langsmith):
    assert tracing.tracing_callbacks() == []
    assert fake_langsmith.made == []


def test_tracer_uses_the_project_and_the_key_from_the_settings(monkeypatch, fake_langsmith):
    turn_on(monkeypatch, key="test-key")
    monkeypatch.setattr(settings, "langsmith_project", "sample-project")

    callbacks = tracing.tracing_callbacks()

    assert len(callbacks) == 1
    assert isinstance(callbacks[0], LangChainTracer)
    assert callbacks[0].project_name == "sample-project"
    assert fake_langsmith.made[0].api_key == "test-key"


def test_one_client_is_reused_for_every_run(monkeypatch, fake_langsmith):
    turn_on(monkeypatch)

    tracing.tracing_callbacks()
    tracing.tracing_callbacks()

    assert len(fake_langsmith.made) == 1


def test_the_key_is_not_shown_when_the_settings_are_printed(monkeypatch):
    monkeypatch.setattr(settings, "langsmith_api_key", "very-secret-key")
    assert "very-secret-key" not in repr(settings)


# 4. The report graph hands the callbacks to the run.
#    A recording callback (tests only) stands in for the tracer.
class RecordingCallback(BaseCallbackHandler):
    def __init__(self):
        self.names = []

    def on_chain_start(self, serialized, inputs, **kwargs):
        self.names.append(kwargs.get("name"))


def test_the_report_run_is_named_and_its_nodes_are_seen(db_session, monkeypatch):
    recorder = RecordingCallback()
    monkeypatch.setattr(report_graph, "tracing_callbacks", lambda: [recorder])
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("5"))

    def fake_generate(messages, tools=None, max_tokens=None):
        return llm_client.LLMResult(
            text="Sample text.", input_tokens=10, output_tokens=5, model="fake-model"
        )

    monkeypatch.setattr(llm_client, "generate", fake_generate)
    user = create_test_user(db_session)
    material = {}
    report_material_service.add_source(material, KEY_DATA, "Company: Sample", "sample data")

    report_graph.run_report_graph(db_session, user, material)

    assert recorder.names[0] == "report"
    for node in ["write", "check", "finish"]:
        assert node in recorder.names
    # nothing had a problem, so the rewrite node never ran
    assert "rewrite" not in recorder.names
