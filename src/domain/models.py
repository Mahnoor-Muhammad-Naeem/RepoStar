"""
Domain models for GitHub Crawler.

All models are immutable (frozen dataclasses) for thread safety
and predictable state management.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class Repository:
    """
    Immutable representation of a GitHub repository.
    
    This is the core domain entity for the crawler.
    Uses GitHub's node_id as the primary identifier for stability.
    """
    id: str  # GitHub node_id (stable across renames)
    owner: str
    name: str
    full_name: str  # owner/name format
    star_count: int
    crawled_at: datetime
    
    def __post_init__(self) -> None:
        """Validate repository data."""
        if not self.id:
            raise ValueError("Repository id cannot be empty")
        if not self.owner:
            raise ValueError("Repository owner cannot be empty")
        if not self.name:
            raise ValueError("Repository name cannot be empty")
        if self.star_count < 0:
            raise ValueError("Star count cannot be negative")


@dataclass(frozen=True)
class RateLimitInfo:
    """
    GitHub API rate limit information.
    
    Tracks remaining points and reset time for rate limiting decisions.
    """
    cost: int  # Points consumed by last query
    remaining: int  # Points remaining in current window
    reset_at: datetime  # When the rate limit resets
    
    @property
    def is_exhausted(self) -> bool:
        """Check if rate limit is exhausted."""
        return self.remaining <= 0
    
    @property
    def seconds_until_reset(self) -> float:
        """Calculate seconds until rate limit resets."""
        delta = self.reset_at - datetime.now(self.reset_at.tzinfo)
        return max(0, delta.total_seconds())


@dataclass(frozen=True)
class CrawlResult:
    """
    Result of a single crawl batch operation.
    
    Contains the fetched repositories and pagination info.
    """
    repositories: tuple[Repository, ...]  # Immutable tuple instead of list
    has_next_page: bool
    end_cursor: Optional[str]
    rate_limit: RateLimitInfo
    total_count: int  # Total repos matching query
    
    @property
    def count(self) -> int:
        """Number of repositories in this batch."""
        return len(self.repositories)


@dataclass(frozen=True)
class CrawlProgress:
    """
    Progress tracking for crawler operation.
    
    Used for logging and monitoring.
    """
    fetched: int
    target: int
    saved: int
    elapsed_seconds: float
    rate_limit_remaining: int
    
    @property
    def percentage(self) -> float:
        """Calculate completion percentage."""
        if self.target == 0:
            return 100.0
        return (self.fetched / self.target) * 100
    
    @property
    def repos_per_second(self) -> float:
        """Calculate crawl rate."""
        if self.elapsed_seconds == 0:
            return 0.0
        return self.fetched / self.elapsed_seconds
