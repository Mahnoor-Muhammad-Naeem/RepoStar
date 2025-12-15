"""
Rate limiter for GitHub API requests.

Implements token bucket algorithm with automatic waiting
when approaching rate limits. Respects both primary and
secondary rate limits.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from ..domain.models import RateLimitInfo

logger = logging.getLogger(__name__)


class RateLimiter:
    """
    Rate limiter for GitHub GraphQL API.
    
    Tracks API usage and automatically waits when approaching limits.
    
    Primary limit: 1,000 points/hour for GITHUB_TOKEN
    Secondary limit: 2,000 points/minute
    """
    
    # Safety margins to avoid hitting hard limits
    MIN_REMAINING_POINTS = 10
    SECONDARY_LIMIT_POINTS_PER_MINUTE = 2000
    
    def __init__(self, points_per_hour: int = 1000) -> None:
        """
        Initialize rate limiter.
        
        Args:
            points_per_hour: Maximum points allowed per hour (default: 1000 for GITHUB_TOKEN)
        """
        self._points_per_hour = points_per_hour
        self._remaining: Optional[int] = None
        self._reset_at: Optional[datetime] = None
        self._requests_this_minute: int = 0
        self._minute_start: datetime = datetime.now(timezone.utc)
        self._lock = asyncio.Lock()
    
    async def update_from_response(self, rate_limit: RateLimitInfo) -> None:
        """
        Update rate limit state from API response.
        
        Args:
            rate_limit: Rate limit info from latest API response
        """
        async with self._lock:
            self._remaining = rate_limit.remaining
            self._reset_at = rate_limit.reset_at
            self._requests_this_minute += 1
            
            # Reset minute counter if a minute has passed
            now = datetime.now(timezone.utc)
            if (now - self._minute_start).total_seconds() >= 60:
                self._requests_this_minute = 1
                self._minute_start = now
    
    async def wait_if_needed(self) -> None:
        """
        Wait if we're approaching rate limits.
        
        Checks both primary (hourly) and secondary (per-minute) limits.
        """
        async with self._lock:
            await self._wait_for_primary_limit()
            await self._wait_for_secondary_limit()
    
    async def _wait_for_primary_limit(self) -> None:
        """Wait if primary rate limit is nearly exhausted."""
        if self._remaining is None:
            return  # No data yet, proceed
        
        if self._remaining <= self.MIN_REMAINING_POINTS:
            if self._reset_at is None:
                logger.warning("Rate limit exhausted but no reset time available")
                await asyncio.sleep(60)  # Default wait
                return
            
            now = datetime.now(timezone.utc)
            wait_seconds = (self._reset_at - now).total_seconds()
            
            if wait_seconds > 0:
                logger.info(
                    f"Rate limit nearly exhausted ({self._remaining} remaining). "
                    f"Waiting {wait_seconds:.1f}s until reset..."
                )
                await asyncio.sleep(wait_seconds + 1)  # Add 1s buffer
                self._remaining = self._points_per_hour  # Assume reset
    
    async def _wait_for_secondary_limit(self) -> None:
        """Wait if approaching secondary per-minute limit."""
        # Estimate points used this minute (rough: 2 points per request)
        estimated_points = self._requests_this_minute * 2
        
        if estimated_points >= self.SECONDARY_LIMIT_POINTS_PER_MINUTE - 100:
            now = datetime.now(timezone.utc)
            seconds_since_minute_start = (now - self._minute_start).total_seconds()
            wait_seconds = max(0, 60 - seconds_since_minute_start + 1)
            
            if wait_seconds > 0:
                logger.debug(
                    f"Approaching secondary rate limit ({estimated_points} points/min). "
                    f"Waiting {wait_seconds:.1f}s..."
                )
                await asyncio.sleep(wait_seconds)
                self._requests_this_minute = 0
                self._minute_start = datetime.now(timezone.utc)
    
    @property
    def remaining(self) -> Optional[int]:
        """Get remaining points (if known)."""
        return self._remaining
    
    @property
    def reset_at(self) -> Optional[datetime]:
        """Get reset time (if known)."""
        return self._reset_at
