"""
Main crawler orchestration service.

Coordinates fetching from GitHub API and storing in PostgreSQL.
Handles progress tracking and graceful shutdown.
"""

import asyncio
import logging
import time
from typing import Optional, List
from datetime import datetime, timezone

from .config import Config, get_config
from .domain.models import Repository, CrawlProgress
from .infrastructure.github_client import GitHubGraphQLClient
from .infrastructure.postgres_repository import PostgresRepositoryStore
from .infrastructure.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


class Crawler:
    """
    Main crawler orchestrator.
    
    Fetches repositories from GitHub and stores them in PostgreSQL.
    Uses multiple search queries to maximize coverage.
    """
    
    # Search queries to diversify repository fetching
    # GitHub search API limits to 1000 results per query, so we use multiple queries
    SEARCH_QUERIES = [
        "stars:>1000",
        "stars:500..1000",
        "stars:200..500",
        "stars:100..200",
        "stars:50..100",
        "stars:20..50",
        "stars:10..20",
        "stars:5..10",
        "stars:1..5",
        "stars:0",
    ]
    
    def __init__(
        self,
        config: Optional[Config] = None,
        github_client: Optional[GitHubGraphQLClient] = None,
        repository_store: Optional[PostgresRepositoryStore] = None,
    ) -> None:
        """
        Initialize crawler.
        
        Args:
            config: Application configuration (uses default if not provided)
            github_client: GitHub client (creates from config if not provided)
            repository_store: Repository store (creates from config if not provided)
        """
        self._config = config or get_config()
        self._rate_limiter = RateLimiter()
        
        self._github_client = github_client or GitHubGraphQLClient(
            config=self._config.github,
            rate_limiter=self._rate_limiter,
        )
        self._repository_store = repository_store or PostgresRepositoryStore(
            config=self._config.database,
        )
        
        self._shutdown_requested = False
        self._total_fetched = 0
        self._total_saved = 0
    
    async def crawl(self, target_count: Optional[int] = None) -> int:
        """
        Execute the crawl operation.
        
        Fetches repositories using multiple search queries and
        stores them in the database.
        
        Args:
            target_count: Target number of repositories to fetch
                         (uses config default if not provided)
            
        Returns:
            Total number of repositories saved
        """
        target = target_count or self._config.crawler.target_count
        start_time = time.time()
        
        logger.info(f"Starting crawl for {target:,} repositories...")
        
        batch_buffer: List[Repository] = []
        query_index = 0
        
        try:
            while self._total_fetched < target and not self._shutdown_requested:
                # Cycle through search queries
                query = self.SEARCH_QUERIES[query_index % len(self.SEARCH_QUERIES)]
                remaining = target - self._total_fetched
                
                logger.info(
                    f"Searching with query '{query}' "
                    f"({self._total_fetched:,}/{target:,} fetched)"
                )
                
                # Fetch repositories from this query
                async for result in self._github_client.search_all(
                    query=query,
                    max_count=min(remaining, 1000),  # GitHub limits to 1000 per query
                ):
                    if self._shutdown_requested:
                        break
                    
                    # Add to buffer
                    batch_buffer.extend(result.repositories)
                    self._total_fetched += result.count
                    
                    # Save batch when buffer is full
                    if len(batch_buffer) >= self._config.crawler.batch_insert_size:
                        await self._save_batch(batch_buffer)
                        batch_buffer = []
                    
                    # Log progress
                    if self._total_fetched % self._config.crawler.progress_interval == 0:
                        elapsed = time.time() - start_time
                        progress = CrawlProgress(
                            fetched=self._total_fetched,
                            target=target,
                            saved=self._total_saved,
                            elapsed_seconds=elapsed,
                            rate_limit_remaining=result.rate_limit.remaining,
                        )
                        self._log_progress(progress)
                    
                    if self._total_fetched >= target:
                        break
                
                query_index += 1
                
                # Break if we've tried all queries without reaching target
                if query_index >= len(self.SEARCH_QUERIES) * 2:
                    logger.warning(
                        f"Exhausted search queries, stopping at {self._total_fetched:,} repos"
                    )
                    break
            
            # Save remaining buffer
            if batch_buffer:
                await self._save_batch(batch_buffer)
            
        finally:
            await self._github_client.close()
        
        elapsed = time.time() - start_time
        logger.info(
            f"Crawl complete: {self._total_saved:,} repositories saved "
            f"in {elapsed:.1f}s ({self._total_saved / elapsed:.1f} repos/sec)"
        )
        
        return self._total_saved
    
    async def _save_batch(self, repositories: List[Repository]) -> None:
        """Save a batch of repositories to the database."""
        if not repositories:
            return
        
        # Run database operation in thread pool to avoid blocking
        loop = asyncio.get_event_loop()
        saved = await loop.run_in_executor(
            None,
            self._repository_store.upsert_batch,
            repositories,
        )
        self._total_saved += len(repositories)
        logger.debug(f"Saved batch of {len(repositories)} repositories")
    
    def _log_progress(self, progress: CrawlProgress) -> None:
        """Log crawl progress."""
        logger.info(
            f"Progress: {progress.fetched:,}/{progress.target:,} "
            f"({progress.percentage:.1f}%) | "
            f"Saved: {progress.saved:,} | "
            f"Rate: {progress.repos_per_second:.1f}/sec | "
            f"Rate limit: {progress.rate_limit_remaining} remaining"
        )
    
    def request_shutdown(self) -> None:
        """Request graceful shutdown of the crawler."""
        logger.info("Shutdown requested, finishing current batch...")
        self._shutdown_requested = True
    
    def close(self) -> None:
        """Close all resources."""
        self._repository_store.close()


async def run_crawler(target_count: Optional[int] = None) -> int:
    """
    Run the crawler with default configuration.
    
    Convenience function for simple usage.
    
    Args:
        target_count: Target number of repositories
        
    Returns:
        Number of repositories saved
    """
    crawler = Crawler()
    try:
        return await crawler.crawl(target_count)
    finally:
        crawler.close()
