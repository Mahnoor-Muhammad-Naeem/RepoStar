"""
Configuration management for GitHub Crawler.

Loads settings from environment variables or .env file.
All configuration is immutable for thread safety.
"""

from dataclasses import dataclass
from typing import Optional
import os
from pathlib import Path


def _load_dotenv() -> None:
    """Load environment variables from .env file if it exists."""
    try:
        from dotenv import load_dotenv
        env_path = Path(__file__).parent.parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
    except ImportError:
        pass  # python-dotenv not installed, use environment variables directly


@dataclass(frozen=True)
class DatabaseConfig:
    """Immutable database configuration."""
    url: str
    pool_size: int = 5
    
    @classmethod
    def from_env(cls) -> "DatabaseConfig":
        """Create configuration from environment variables."""
        url = os.getenv("DATABASE_URL")
        if not url:
            raise ValueError("DATABASE_URL environment variable is required")
        
        pool_size = int(os.getenv("DB_POOL_SIZE", "5"))
        return cls(url=url, pool_size=pool_size)


@dataclass(frozen=True)
class GitHubConfig:
    """Immutable GitHub API configuration."""
    token: str
    api_url: str = "https://api.github.com/graphql"
    max_retries: int = 5
    batch_size: int = 100  # Max items per GraphQL request
    
    @classmethod
    def from_env(cls) -> "GitHubConfig":
        """Create configuration from environment variables."""
        token = os.getenv("GITHUB_TOKEN")
        if not token:
            raise ValueError("GITHUB_TOKEN environment variable is required")
        
        return cls(
            token=token,
            api_url=os.getenv("GITHUB_API_URL", "https://api.github.com/graphql"),
            max_retries=int(os.getenv("GITHUB_MAX_RETRIES", "5")),
            batch_size=int(os.getenv("GITHUB_BATCH_SIZE", "100")),
        )


@dataclass(frozen=True)
class CrawlerConfig:
    """Immutable crawler configuration."""
    target_count: int = 100_000
    batch_insert_size: int = 500
    progress_interval: int = 1000  # Log progress every N repos
    
    @classmethod
    def from_env(cls) -> "CrawlerConfig":
        """Create configuration from environment variables."""
        return cls(
            target_count=int(os.getenv("CRAWLER_TARGET_COUNT", "100000")),
            batch_insert_size=int(os.getenv("CRAWLER_BATCH_SIZE", "500")),
            progress_interval=int(os.getenv("CRAWLER_PROGRESS_INTERVAL", "1000")),
        )


@dataclass(frozen=True)
class Config:
    """Main application configuration container."""
    database: DatabaseConfig
    github: GitHubConfig
    crawler: CrawlerConfig
    
    @classmethod
    def from_env(cls) -> "Config":
        """Create full configuration from environment variables."""
        _load_dotenv()
        return cls(
            database=DatabaseConfig.from_env(),
            github=GitHubConfig.from_env(),
            crawler=CrawlerConfig.from_env(),
        )


def get_config() -> Config:
    """Get application configuration. Factory function for dependency injection."""
    return Config.from_env()
