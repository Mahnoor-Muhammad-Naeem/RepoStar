"""
CLI entry point for GitHub Crawler.

Provides commands for database setup, crawling, and exporting.
"""

import argparse
import asyncio
import logging
import sys
from typing import Optional

from .config import get_config, Config
from .crawler import Crawler
from .infrastructure.postgres_repository import PostgresRepositoryStore


def setup_logging(verbose: bool = False) -> None:
    """Configure logging for the application."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    
    # Reduce noise from HTTP library
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def cmd_setup_db(args: argparse.Namespace, config: Config) -> int:
    """Set up database schema."""
    logger = logging.getLogger(__name__)
    logger.info("Setting up database schema...")
    
    store = PostgresRepositoryStore(config.database)
    try:
        store.setup_schema()
        logger.info("Database schema setup complete")
        return 0
    except Exception as e:
        logger.error(f"Failed to setup database: {e}")
        return 1
    finally:
        store.close()


def cmd_crawl(args: argparse.Namespace, config: Config) -> int:
    """Run the crawler."""
    logger = logging.getLogger(__name__)
    
    target_count = args.count or config.crawler.target_count
    logger.info(f"Starting crawl for {target_count:,} repositories...")
    
    crawler = Crawler(config=config)
    
    try:
        saved = asyncio.run(crawler.crawl(target_count))
        logger.info(f"Crawl complete: {saved:,} repositories saved")
        return 0
    except KeyboardInterrupt:
        logger.info("Crawl interrupted by user")
        crawler.request_shutdown()
        return 1
    except Exception as e:
        logger.error(f"Crawl failed: {e}")
        return 1
    finally:
        crawler.close()


def cmd_export(args: argparse.Namespace, config: Config) -> int:
    """Export database to file."""
    logger = logging.getLogger(__name__)
    
    output_path = args.output or "repositories.csv"
    logger.info(f"Exporting repositories to {output_path}...")
    
    store = PostgresRepositoryStore(config.database)
    try:
        count = store.export_csv(output_path)
        logger.info(f"Exported {count:,} repositories to {output_path}")
        return 0
    except Exception as e:
        logger.error(f"Export failed: {e}")
        return 1
    finally:
        store.close()


def cmd_stats(args: argparse.Namespace, config: Config) -> int:
    """Show database statistics."""
    logger = logging.getLogger(__name__)
    
    store = PostgresRepositoryStore(config.database)
    try:
        count = store.get_count()
        logger.info(f"Total repositories in database: {count:,}")
        return 0
    except Exception as e:
        logger.error(f"Failed to get stats: {e}")
        return 1
    finally:
        store.close()


def main(argv: Optional[list] = None) -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="GitHub Repository Star Crawler",
        prog="github-crawler",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose logging",
    )
    
    subparsers = parser.add_subparsers(dest="command", help="Available commands")
    
    # setup-db command
    setup_parser = subparsers.add_parser(
        "setup-db",
        help="Set up database schema",
    )
    
    # crawl command
    crawl_parser = subparsers.add_parser(
        "crawl",
        help="Crawl GitHub repositories",
    )
    crawl_parser.add_argument(
        "-c", "--count",
        type=int,
        help="Number of repositories to crawl (default: 100000)",
    )
    
    # export command
    export_parser = subparsers.add_parser(
        "export",
        help="Export database to CSV",
    )
    export_parser.add_argument(
        "-o", "--output",
        type=str,
        default="repositories.csv",
        help="Output file path (default: repositories.csv)",
    )
    export_parser.add_argument(
        "-f", "--format",
        type=str,
        choices=["csv", "json"],
        default="csv",
        help="Output format (default: csv)",
    )
    
    # stats command
    stats_parser = subparsers.add_parser(
        "stats",
        help="Show database statistics",
    )
    
    args = parser.parse_args(argv)
    setup_logging(args.verbose)
    
    if not args.command:
        parser.print_help()
        return 1
    
    try:
        config = get_config()
    except ValueError as e:
        logging.error(f"Configuration error: {e}")
        return 1
    
    commands = {
        "setup-db": cmd_setup_db,
        "crawl": cmd_crawl,
        "export": cmd_export,
        "stats": cmd_stats,
    }
    
    handler = commands.get(args.command)
    if handler:
        return handler(args, config)
    
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
