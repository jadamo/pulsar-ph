from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    arxiv_categories: list[str] = ["astro-ph.CO"]
    fetch_interval_hours: int = 24
    min_signals_before_retrain: int = 10
    model_embedding_dim: int = 768

    class Config:
        env_file = ".env"

settings = Settings()