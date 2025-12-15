"""
GitHub GraphQL API client.

Implements the GitHubClient interface with proper rate limiting,
retry logic, and pagination support.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional, AsyncIterator

import httpx

from ..config import GitHubConfig
from ..domain.models import Repository, CrawlResult, RateLimitInfo
from .rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

# GraphQL query for searching repositories
SEARCH_QUERY = """
query SearchRepositories($query: String!, $first: Int!, $after: String) {
  rateLimit {
    cost
    remaining
    resetAt
  }
  search(query: $query, type: REPOSITORY, first: $first, after: $after) {
    pageInfo {
      hasNextPage
      endCursor
    }
    repositoryCount
    nodes {
      ... on Repository {
        id
        name
        owner {
          login
        }
        nameWithOwner
        stargazerCount
      }
    }
  }
}
"""


class GitHubGraphQLClient:
    """
    GitHub GraphQL API client with rate limiting and retry support.
    
    Implements the GitHubClient protocol defined in domain.interfaces.
    """
    
    def __init__(
        self,
        config: GitHubConfig,
        rate_limiter: Optional[RateLimiter] = None,
    ) -> None:
        """
        Initialize GitHub client.
        
        Args:
            config: GitHub configuration
            rate_limiter: Optional rate limiter (creates default if not provided)
        """
        self._config = config
        self._rate_limiter = rate_limiter or RateLimiter()
        self._client = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {config.token}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )
    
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
        # Wait if approaching rate limits
        await self._rate_limiter.wait_if_needed()
        
        variables = {
            "query": query,
            "first": min(first, 100),  # GitHub max is 100
            "after": after,
        }
        
        response_data = await self._execute_with_retry(
            SEARCH_QUERY,
            variables,
        )
        
        return self._parse_search_response(response_data)
    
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
        fetched = 0
        cursor: Optional[str] = None
        
        while fetched < max_count:
            remaining = max_count - fetched
            batch_size = min(100, remaining)
            
            result = await self.search_repositories(
                query=query,
                first=batch_size,
                after=cursor,
            )
            
            if result.count == 0:
                logger.info("No more repositories found")
                break
            
            yield result
            
            fetched += result.count
            cursor = result.end_cursor
            
            if not result.has_next_page:
                logger.info("Reached end of search results")
                break
            
            logger.debug(
                f"Fetched {fetched}/{max_count} repos, "
                f"rate limit remaining: {result.rate_limit.remaining}"
            )
    
    async def _execute_with_retry(
        self,
        query: str,
        variables: dict,
    ) -> dict:
        """
        Execute GraphQL query with exponential backoff retry.
        
        Args:
            query: GraphQL query string
            variables: Query variables
            
        Returns:
            Response data dict
            
        Raises:
            httpx.HTTPError: If all retries fail
        """
        last_exception: Optional[Exception] = None
        
        for attempt in range(self._config.max_retries):
            try:
                response = await self._client.post(
                    self._config.api_url,
                    json={"query": query, "variables": variables},
                )
                
                # Check for rate limit headers
                if response.status_code == 403:
                    retry_after = response.headers.get("Retry-After", "60")
                    wait_time = int(retry_after)
                    logger.warning(
                        f"Rate limited (403). Waiting {wait_time}s..."
                    )
                    await asyncio.sleep(wait_time)
                    continue
                
                response.raise_for_status()
                data = response.json()
                
                # Check for GraphQL errors
                if "errors" in data:
                    errors = data["errors"]
                    error_msgs = [e.get("message", str(e)) for e in errors]
                    
                    # Check for rate limit errors
                    if any("rate limit" in msg.lower() for msg in error_msgs):
                        wait_time = 2 ** attempt * 10  # Exponential backoff
                        logger.warning(
                            f"Rate limit error. Waiting {wait_time}s..."
                        )
                        await asyncio.sleep(wait_time)
                        continue
                    
                    raise ValueError(f"GraphQL errors: {error_msgs}")
                
                return data["data"]
                
            except httpx.HTTPStatusError as e:
                last_exception = e
                if e.response.status_code == 502:
                    # Server error, retry with backoff
                    wait_time = 2 ** attempt
                    logger.warning(
                        f"Server error (502), attempt {attempt + 1}/{self._config.max_retries}. "
                        f"Waiting {wait_time}s..."
                    )
                    await asyncio.sleep(wait_time)
                    continue
                raise
                
            except httpx.RequestError as e:
                last_exception = e
                wait_time = 2 ** attempt
                logger.warning(
                    f"Request error: {e}, attempt {attempt + 1}/{self._config.max_retries}. "
                    f"Waiting {wait_time}s..."
                )
                await asyncio.sleep(wait_time)
        
        raise last_exception or RuntimeError("All retries failed")
    
    def _parse_search_response(self, data: dict) -> CrawlResult:
        """
        Parse GraphQL search response into CrawlResult.
        
        Args:
            data: Response data from GraphQL API
            
        Returns:
            Parsed CrawlResult
        """
        rate_limit_data = data["rateLimit"]
        search_data = data["search"]
        page_info = search_data["pageInfo"]
        
        # Parse rate limit info
        reset_at = datetime.fromisoformat(
            rate_limit_data["resetAt"].replace("Z", "+00:00")
        )
        rate_limit = RateLimitInfo(
            cost=rate_limit_data["cost"],
            remaining=rate_limit_data["remaining"],
            reset_at=reset_at,
        )
        
        # Update rate limiter with new info
        asyncio.create_task(
            self._rate_limiter.update_from_response(rate_limit)
        )
        
        # Parse repositories
        crawled_at = datetime.now(timezone.utc)
        repositories = []
        
        for node in search_data["nodes"]:
            if node is None:
                continue  # Skip deleted/inaccessible repos
            
            try:
                repo = Repository(
                    id=node["id"],
                    owner=node["owner"]["login"],
                    name=node["name"],
                    full_name=node["nameWithOwner"],
                    star_count=node["stargazerCount"],
                    crawled_at=crawled_at,
                )
                repositories.append(repo)
            except (KeyError, TypeError) as e:
                logger.warning(f"Failed to parse repository node: {e}")
                continue
        
        return CrawlResult(
            repositories=tuple(repositories),
            has_next_page=page_info["hasNextPage"],
            end_cursor=page_info["endCursor"],
            rate_limit=rate_limit,
            total_count=search_data["repositoryCount"],
        )
    
    async def close(self) -> None:
        """Close HTTP client and release resources."""
        await self._client.aclose()
