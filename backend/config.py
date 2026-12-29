from pathlib import Path

from pydantic_settings import BaseSettings

BACKEND_DIR = Path(__file__).resolve().parent

class Settings(BaseSettings):
    arxiv_categories: list[str] = ["astro-ph.CO"]
    fetch_interval_hours: int = 24
    min_signals_before_retrain: int = 10
    model_embedding_dim: int = 768
    # SQLite file holding papers, interactions, and saved/liked state.
    # Override with the DATABASE_PATH environment variable (e.g. for testing).
    database_path: Path = BACKEND_DIR / "data" / "pulsar.db"
    # Trained ranking weights (head + author embeddings; the frozen encoder isn't saved).
    # A `.json` file with the same name stores training stats. Override with MODEL_WEIGHTS_PATH.
    model_weights_path: Path = BACKEND_DIR / "data" / "model.pt"
    # How many no-feedback ("Ignore") papers to include when training, most recent first
    max_unlabeled_for_training: int = 2000

    class Config:
        env_file = ".env"

settings = Settings()
