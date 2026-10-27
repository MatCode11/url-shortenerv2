from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    database_url: str
    secret_key: str
    access_token_minutes: int = 60
    redis_url: str = "redis://localhost:6379/0"
    cache_ttl_seconds: int = 3600


settings = Settings()
