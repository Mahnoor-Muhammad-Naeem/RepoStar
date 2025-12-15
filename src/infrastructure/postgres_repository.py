"""
PostgreSQL repository implementation.

Implements the RepositoryStore interface with efficient
batch operations and upsert support.
"""

import csv
import logging
from datetime import datetime, timezone
from typing import Optional, Iterable
from contextlib import contextmanager

import psycopg2
from psycopg2 import pool, sql
from psycopg2.extras import execute_values

from ..config import DatabaseConfig
from ..domain.models import Repository

logger = logging.getLogger(__name__)


class PostgresRepositoryStore:
    """
    PostgreSQL implementation of RepositoryStore.
    
    Uses connection pooling and batch upserts for efficiency.
    """
    
    def __init__(self, config: DatabaseConfig) -> None:
        """
        Initialize PostgreSQL store.
        
        Args:
            config: Database configuration
        """
        self._config = config
        self._pool: Optional[pool.ThreadedConnectionPool] = None
        self._init_pool()
    
    def _init_pool(self) -> None:
        """Initialize connection pool."""
        try:
            self._pool = pool.ThreadedConnectionPool(
                minconn=1,
                maxconn=self._config.pool_size,
                dsn=self._config.url,
            )
            logger.info("Database connection pool initialized")
        except psycopg2.Error as e:
            logger.error(f"Failed to initialize connection pool: {e}")
            raise
    
    @contextmanager
    def _get_connection(self):
        """Get a connection from the pool."""
        if self._pool is None:
            raise RuntimeError("Connection pool not initialized")
        
        conn = self._pool.getconn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self._pool.putconn(conn)
    
    def setup_schema(self) -> None:
        """Create necessary database tables and indexes."""
        schema_sql = """
        -- Main repositories table (efficient for updates)
        CREATE TABLE IF NOT EXISTS repositories (
            id VARCHAR(255) PRIMARY KEY,
            owner VARCHAR(255) NOT NULL,
            name VARCHAR(255) NOT NULL,
            full_name VARCHAR(512) NOT NULL,
            star_count INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            crawled_at TIMESTAMP NOT NULL,
            
            CONSTRAINT unique_full_name UNIQUE (full_name)
        );

        -- Indexes for efficient querying
        CREATE INDEX IF NOT EXISTS idx_repositories_star_count 
            ON repositories(star_count DESC);
        CREATE INDEX IF NOT EXISTS idx_repositories_updated_at 
            ON repositories(updated_at);
        CREATE INDEX IF NOT EXISTS idx_repositories_owner 
            ON repositories(owner);

        -- Optional: For future metadata expansion
        CREATE TABLE IF NOT EXISTS repository_metadata (
            id SERIAL PRIMARY KEY,
            repository_id VARCHAR(255) REFERENCES repositories(id) ON DELETE CASCADE,
            metadata_type VARCHAR(50) NOT NULL,
            metadata_id VARCHAR(255) NOT NULL,
            data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            
            CONSTRAINT unique_metadata UNIQUE (repository_id, metadata_type, metadata_id)
        );

        CREATE INDEX IF NOT EXISTS idx_metadata_type 
            ON repository_metadata(metadata_type);
        CREATE INDEX IF NOT EXISTS idx_metadata_repo 
            ON repository_metadata(repository_id);
        """
        
        with self._get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(schema_sql)
        
        logger.info("Database schema created/verified")
    
    def upsert_batch(self, repositories: Iterable[Repository]) -> int:
        """
        Insert or update repositories in batch.
        
        Uses PostgreSQL's ON CONFLICT DO UPDATE for efficient upserts.
        Only updates rows where data has actually changed.
        
        Args:
            repositories: Iterable of Repository objects to save
            
        Returns:
            Number of rows affected (inserted + updated)
        """
        repos_list = list(repositories)
        if not repos_list:
            return 0
        
        # Prepare data for batch insert
        values = [
            (
                repo.id,
                repo.owner,
                repo.name,
                repo.full_name,
                repo.star_count,
                repo.crawled_at,
            )
            for repo in repos_list
        ]
        
        upsert_sql = """
            INSERT INTO repositories (id, owner, name, full_name, star_count, crawled_at)
            VALUES %s
            ON CONFLICT (id) DO UPDATE SET
                owner = EXCLUDED.owner,
                name = EXCLUDED.name,
                full_name = EXCLUDED.full_name,
                star_count = EXCLUDED.star_count,
                updated_at = CURRENT_TIMESTAMP,
                crawled_at = EXCLUDED.crawled_at
            WHERE repositories.star_count != EXCLUDED.star_count
                OR repositories.name != EXCLUDED.name
                OR repositories.owner != EXCLUDED.owner
        """
        
        with self._get_connection() as conn:
            with conn.cursor() as cursor:
                execute_values(
                    cursor,
                    upsert_sql,
                    values,
                    template="(%s, %s, %s, %s, %s, %s)",
                    page_size=500,
                )
                affected = cursor.rowcount
        
        logger.debug(f"Upserted {len(repos_list)} repos, {affected} rows affected")
        return len(repos_list)  # execute_values doesn't return accurate rowcount
    
    def get_count(self) -> int:
        """Get total count of repositories in storage."""
        with self._get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM repositories")
                result = cursor.fetchone()
                return result[0] if result else 0
    
    def get_all(self, limit: Optional[int] = None) -> list[Repository]:
        """
        Retrieve all repositories from storage.
        
        Args:
            limit: Optional limit on number of results
            
        Returns:
            List of Repository objects
        """
        query = "SELECT id, owner, name, full_name, star_count, crawled_at FROM repositories"
        if limit:
            query += f" LIMIT {limit}"
        
        with self._get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(query)
                rows = cursor.fetchall()
        
        return [
            Repository(
                id=row[0],
                owner=row[1],
                name=row[2],
                full_name=row[3],
                star_count=row[4],
                crawled_at=row[5] if isinstance(row[5], datetime) else datetime.now(timezone.utc),
            )
            for row in rows
        ]
    
    def export_csv(self, filepath: str) -> int:
        """
        Export all repositories to CSV file.
        
        Args:
            filepath: Path to output CSV file
            
        Returns:
            Number of rows exported
        """
        query = """
            SELECT id, owner, name, full_name, star_count, created_at, updated_at, crawled_at
            FROM repositories
            ORDER BY star_count DESC
        """
        
        with self._get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(query)
                rows = cursor.fetchall()
        
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "id", "owner", "name", "full_name", "star_count",
                "created_at", "updated_at", "crawled_at"
            ])
            writer.writerows(rows)
        
        count = len(rows)
        logger.info(f"Exported {count} repositories to {filepath}")
        return count
    
    def close(self) -> None:
        """Close database connections and release resources."""
        if self._pool:
            self._pool.closeall()
            self._pool = None
            logger.info("Database connection pool closed")
