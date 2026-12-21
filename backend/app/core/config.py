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

    
    jwt_secret_key: str = Field(repr=False)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    log_level: str = "INFO"

    openai_model: str
    llm_input_price_per_million: Decimal
    llm_output_price_per_million: Decimal
    llm_budget_usd: Decimal

    llm_max_output_tokens: int = 1000
    llm_timeout_seconds: int = 30

    chat_history_limit: int = 10

# 4. One settings object, used by the whole app
settings = Settings()