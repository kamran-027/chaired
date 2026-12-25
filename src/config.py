from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram
    telegram_bot_token: str = Field(default="")
    telegram_chat_id: str = Field(default="")

    # LLM (defaults to Groq OpenAI-compatible endpoint; also works with OpenRouter/OpenAI/Gemini)
    llm_provider: str = Field(default="openai")
    llm_api_key: str = Field(default="")
    llm_base_url: str = Field(default="https://api.groq.com/openai/v1")
    llm_model: str = Field(default="openai/gpt-oss-120b")

    # Matching thresholds
    target_budget_inr: int = Field(default=3000)
    max_negotiable_inr: int = Field(default=4500)
    min_match_score: int = Field(default=55)
    max_digest_items: int = Field(default=10)

    # Sources (web_search avoids datacenter 403s on Railway; direct scrapers optional)
    enable_web_search: bool = Field(default=True)
    web_search_provider: str = Field(default="tavily")  # tavily | serper
    web_search_api_key: str = Field(default="")
    web_search_days: int = Field(default=7)
    enable_reddit: bool = Field(default=False)
    enable_olx: bool = Field(default=False)
    reddit_subreddits: str = Field(default="navimumbai,MumbaiMarketplace")
    lookback_hours: int = Field(default=48)
    user_agent: str = Field(
        default="chaired-navi-mumbai-chair-finder/1.0 (personal-use cron monitor)"
    )

    # Persistence
    db_path: str = Field(default="./data/chaired.db")

    # Execution
    log_level: str = Field(default="INFO")
    dry_run: bool = Field(default=False)

    @property
    def subreddit_list(self) -> list[str]:
        return [s.strip() for s in self.reddit_subreddits.split(",") if s.strip()]


def load_settings() -> Settings:
    return Settings()
