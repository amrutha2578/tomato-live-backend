from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    database_url: str = "sqlite:///./tomato.db"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "dev-secret-change-me"
    webhook_secret: str = "whsec_aiopen_r2_test"
    enable_eval_actors: bool = True
    offer_ttl_seconds: int = 30
    location_ttl_seconds: int = 60
    dispatch_radius_km: float = 5.0
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
