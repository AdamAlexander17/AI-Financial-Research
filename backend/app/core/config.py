from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from decimal import Decimal
from pydantic import Field


# 2. Path of the .env file (it is in the project root)
#    config.py -> core -> app -> backend -> AI-Financial-Research
ROOT_DIR = Path(__file__).resolve().parents[3]
ENV_FILE = ROOT_DIR / ".env"



# 3. Settings class: every value comes from .env
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    app_name: str = "AI Financial Research"
    environment: str = "development"
    openai_api_key: str = Field(repr=False)
    database_url: str = Field(repr=False)

    tavily_api_key: str = Field(default="", repr=False)
    web_search_max_results: int = 5
    web_search_timeout_seconds: int = 15


    web_search_daily_limit: int = 20
    web_search_monthly_limit: int = 900

    # How many reports one organization may ask for in one day. A report costs LLM
    # calls and two web searches, and the LLM budget is shared by the whole app.
    report_daily_limit: int = 20


    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = Field(default="", repr=False)
    qdrant_collection: str = "document_chunks"
    qdrant_timeout_seconds: int = 10

    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    embedding_price_per_million: Decimal = Decimal("0.02")
    upload_dir: str = "uploads"
    
    jwt_secret_key: str = Field(repr=False)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    log_level: str = "INFO"

    openai_model: str
    llm_input_price_per_million: Decimal
    llm_output_price_per_million: Decimal
    llm_budget_usd: Decimal

    llm_max_output_tokens: int = 1000
    # A report section needs more room: the model's thinking counts as output too
    report_max_output_tokens: int = 3000
    # Reading one page of an annual report: the filled form plus the model's thinking
    annual_report_max_output_tokens: int = 3000
    llm_timeout_seconds: int = 30

    chat_history_limit: int = 10

    # LangSmith shows every step of a graph run on its website. Development only.
    # The prompts and answers are sent to LangSmith, so it is off unless turned on.
    langsmith_tracing: bool = False
    langsmith_api_key: str = Field(default="", repr=False)
    langsmith_project: str = "ai-financial-research"

# 4. One settings object, used by the whole app
settings = Settings()