"""
Domain interfaces (Protocols) for GitHub Crawler.

These define the contracts between layers, implementing the
anti-corruption layer pattern. Infrastructure implementations
must conform to these interfaces.
"""

from typing import Protocol, Optional, Iterable, AsyncIterator
from datetime import datetime

from .models import Repository, CrawlResult


class RepositoryStore(Protocol):
    """
    Repository storage interface (anti-corruption layer).
    
    Defines operations for persisting and retrieving repositories.
    Implementations should handle efficient batch operations.
    """
    
    def setup_schema(self) -> None:
        """Create necessary database tables and indexes."""
        ...
    
    def upsert_batch(self, repositories: Iterable[Repository]) -> int:
        """
        Insert or update repositories in batch.
        
        Uses upsert semantics - existing records are updated,
        new records are inserted. Returns count of affected rows.
        
        Args:
            repositories: Iterable of Repository objects to save
            
        Returns:
            Number of rows affected (inserted + updated)
        """
        ...
    
    def get_count(self) -> int:
        """Get total count of repositories in storage."""
        ...
    
    def get_all(self, limit: Optional[int] = None) -> list[Repository]:
        """
        Retrieve all repositories from storage.
        
        Args:
            limit: Optional limit on number of results
            
        Returns:
            List of Repository objects
        """
        ...
    
    def export_csv(self, filepath: str) -> int:
        """
        Export all repositories to CSV file.
        
        Args:
            filepath: Path to output CSV file
            
        Returns:
            Number of rows exported
        """
        ...
    
    def close(self) -> None:
        """Close database connections and release resources."""
        ...


class GitHubClient(Protocol):
    """
    GitHub API client interface (anti-corruption layer).
    
    Defines operations for fetching repository data from GitHub.
    Implementations should handle rate limiting and retries.
    """
    
    async def search_repositories(
        self,
        query: str,
        first: int = 100,
        after: Optional[str] = None,
    ) -> CrawlResult:
        """
        Search for repositories matching a query.
        
        Args:
            query: GitHub search query string
            first: Number of results to fetch (max 100)
            after: Cursor for pagination
            
        Returns:
            CrawlResult with repositories and pagination info
        """
        ...
    
    async def search_all(
        self,
        query: str,
        max_count: int,
    ) -> AsyncIterator[CrawlResult]:
        """
        Search repositories with automatic pagination.
        
        Yields batches of results until max_count is reached
        or no more results are available.
        
        Args:
            query: GitHub search query string
            max_count: Maximum total repositories to fetch
            
        Yields:
            CrawlResult batches
        """
        ...
    
    async def close(self) -> None:
        """Close HTTP connections and release resources."""
        ...
