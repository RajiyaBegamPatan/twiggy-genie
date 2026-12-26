"""Settings, read from environment variables or a local .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    cookie_secure: bool = False
    simulator_speed: float = 10.0
    vercel: bool = False  # Vercel sets VERCEL=1 for us

    # Genie's AI models, tried in this order as "provider:model"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    groq_api_key: str = ""
    genie_models: str = (
        "openai:gpt-6-luna,gemini:gemini-3.5-flash-lite,gemini:gemini-3.1-flash-lite,"
        "groq:openai/gpt-oss-120b,groq:openai/gpt-oss-20b"
    )

    # Genie's voice. Without a key, the browser's own voice is used.
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "ftDdhfYtmfGP0tFlBYA1"  # "Alisha", an Indian voice
    voice_characters_a_day: int = 6000  # for the whole site
    voice_characters_a_day_each: int = 2500  # for one user
    recordings_a_day: int = 400  # for the whole site
    recordings_a_day_each: int = 80  # for one user

    # Business rules
    high_value_limit: int = 2000  # rupees; above this we must ask the user again
    confirmation_minutes: int = 10  # how long a confirmation id stays valid
    token_days: int = 60  # long enough for the live link to work until 31 Jan

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url.strip()
        if not url and self.vercel:
            raise RuntimeError("Set DATABASE_URL in the Vercel project settings.")
        if not url:
            return "sqlite:///./twiggy.db"
        # Neon gives "postgresql://..."; SQLAlchemy needs to be told to use psycopg 3.
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
