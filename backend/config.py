import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR.parent / ".env")
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / "backend.env", override=True)


class Settings:
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    openrouter_api_key: str = os.getenv("OPENROUTER_API_KEY", "").strip()
    openrouter_model: str = os.getenv("OPENROUTER_MODEL", "particle-ai/particle-1:free")
    openrouter_fallback_model: str = os.getenv(
        "OPENROUTER_FALLBACK_MODEL", "baidu/ernie-5.5-flash-preview:free"
    ).strip()
    nvidia_api_key: str = os.getenv("NVIDIA_API_KEY", "").strip()
    nvidia_model: str = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
    llm_provider: str = os.getenv(
        "LLM_PROVIDER", "openrouter" if openrouter_api_key else "gemini"
    ).strip().lower()

    geoapify_api_key: str = os.getenv("GEOAPIFY_API_KEY", "")
    tomtom_api_key: str = os.getenv("TOMTOM_API_KEY", "")
    openweather_api_key: str = os.getenv("OPENWEATHER_API_KEY", "")

    duffel_api_key: str = os.getenv("DUFFEL_API_KEY", "")
    liteapi_key: str = os.getenv("LITEAPI_KEY", "")

    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))

    # For an online copy. The defaults suit running it on your own computer.
    app_password: str = os.getenv("APP_PASSWORD", "")
    require_login: bool = os.getenv("REQUIRE_LOGIN", "") == "1"
    public_access: bool = os.getenv("PUBLIC_ACCESS", "") == "1"  # no password, and trips are private to each browser
    visitor_daily_limit: int = int(os.getenv("VISITOR_DAILY_LIMIT") or 10)  # only with public_access
    daily_message_limit: int = int(os.getenv("DAILY_MESSAGE_LIMIT") or 0)  # 0 means no limit
    backup_dir: str = os.getenv("BACKUP_DIR", "")

    # A relative path counts from this folder, so starting the backend elsewhere doesn't open another database.
    database_path: str = str(BASE_DIR / os.getenv("DATABASE_PATH", "travel_agent.db"))


settings = Settings()
