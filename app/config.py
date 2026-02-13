from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "tapu-sync-bridge"
    log_level: str = "INFO"
    upload_dir: str = "./uploads"
    chunk_size: int = 5000

    # Target PostgreSQL (MDB tabloları buraya yazılır)
    target_pg_dsn: str = "postgresql://postgres:postgres@target-db:5432/target"
    target_schema: str = "public"

    # Source PostgreSQL (tk_parsel burada)
    source_pg_dsn: str = "postgresql://postgres:postgres@source-db:5432/tkgm"
    source_schema: str = "public"
    source_parsel_table: str = "tk_parsel"


settings = Settings()