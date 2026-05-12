from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Database
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "meddb"
    postgres_user: str = "meduser"
    postgres_password: str = "medpassword"

    # Redis
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_password: str = "redispassword"
    redis_ttl: int = 86400  # 24 hours

    # NLP
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_dim: int = 384

    # API
    log_level: str = "info"
    cors_origins: str = "*"
    max_results: int = 20

    # Recommender weights
    weight_composition: float = 0.50
    weight_symptom: float = 0.30
    weight_semantic: float = 0.20

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/0"


@lru_cache
def get_settings() -> Settings:
    return Settings()
