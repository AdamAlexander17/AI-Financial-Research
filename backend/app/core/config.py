from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


# 2. .env file ka path (project root mein hai)
#    config.py -> core -> app -> backend -> AI-Financial-Research
ROOT_DIR = Path(__file__).resolve().parents[3]
ENV_FILE = ROOT_DIR / ".env"



# 3. Settings class: har variable .env se aata hai
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    app_name: str = "AI Financial Research"
    environment: str = "development"
    openai_api_key: str
    database_url: str
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60


# 4. Ek hi settings object, poora app yahi use karega
settings = Settings()