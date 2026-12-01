from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://cardioflow:cardioflow_secret@db:5432/cardioflow_db"
    REDIS_URL: str = "redis://redis:6379/0"
    JWT_SECRET: str = "super-secret-jwt-key-change-in-prod-2026"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    AI_AGENT_MODE: str = "integrated"
    CARDIOFLOW_API_TOKEN: str = "cardioflow-internal-secret-token-2026"
    CARDIOFLOW_SUMMARY_MODE: str = "template"
    CARDIOFLOW_ADHERENCE_MODE: str = "local"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"

    class Config:
        env_file = ".env"


settings = Settings()
