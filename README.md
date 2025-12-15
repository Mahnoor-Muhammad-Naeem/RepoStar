# GitHub Repository Star Crawler

A high-performance GitHub repository crawler that fetches star counts for 100,000+ repositories using GitHub's GraphQL API and stores them in PostgreSQL.

## Features

- 🚀 **Fast crawling** using GitHub's GraphQL API with batch fetching
- 🔄 **Rate limit handling** with automatic backoff and retry
- 💾 **Efficient storage** with PostgreSQL upserts (minimal row updates)
- 📊 **Progress tracking** with real-time statistics
- 🔧 **Clean architecture** with separation of concerns
- 🤖 **GitHub Actions** ready with automated daily crawls

## Architecture

```
src/
├── domain/           # Core business logic
│   ├── models.py     # Immutable domain models
│   └── interfaces.py # Protocol definitions (anti-corruption layer)
├── infrastructure/   # External integrations
│   ├── github_client.py     # GraphQL API client
│   ├── postgres_repository.py # Database operations
│   └── rate_limiter.py      # Rate limit tracking
├── config.py         # Configuration management
├── crawler.py        # Main orchestration
└── main.py          # CLI entry point
```

## Quick Start

### Prerequisites

- Python 3.11+
- PostgreSQL database (local or Neon)
- GitHub Personal Access Token (or use GITHUB_TOKEN in Actions)

### Installation

```bash
# Clone the repository
git clone https://github.com/YOUR_USERNAME/github-crawler.git
cd github-crawler

# Install dependencies
pip install -e .
```

### Configuration

Create a `.env` file:

```env
DATABASE_URL=postgresql://user:password@host:5432/database
GITHUB_TOKEN=ghp_your_token_here
```

Or use environment variables directly.

### Usage

```bash
# Setup database schema
python -m src setup-db

# Crawl repositories (default: 100,000)
python -m src crawl

# Crawl specific count
python -m src crawl --count 10000

# Export to CSV
python -m src export --output repos.csv

# Check statistics
python -m src stats
```

## GitHub Actions

The workflow runs automatically daily or can be triggered manually:

1. **PostgreSQL Service Container** - Spins up a PostgreSQL instance
2. **Setup & Dependencies** - Installs Python and project dependencies
3. **Setup PostgreSQL** - Creates database schema
4. **Crawl Stars** - Fetches 100,000 repositories
5. **Export & Upload** - Saves results as a downloadable artifact

No special permissions or secrets required - uses the default `GITHUB_TOKEN`.

## Database Schema

### Repositories Table

| Column | Type | Description |
|--------|------|-------------|
| id | VARCHAR(255) | GitHub node_id (stable across renames) |
| owner | VARCHAR(255) | Repository owner |
| name | VARCHAR(255) | Repository name |
| full_name | VARCHAR(512) | owner/name format |
| star_count | INTEGER | Current star count |
| created_at | TIMESTAMP | Record creation time |
| updated_at | TIMESTAMP | Last update time |
| crawled_at | TIMESTAMP | When this data was fetched |

### Efficient Updates

Uses PostgreSQL's `ON CONFLICT DO UPDATE` with conditional updates:

```sql
INSERT INTO repositories (...)
ON CONFLICT (id) DO UPDATE SET
    star_count = EXCLUDED.star_count,
    updated_at = CURRENT_TIMESTAMP
WHERE repositories.star_count != EXCLUDED.star_count;
```

This ensures minimal rows are affected when re-crawling.

---

## Scaling to 500 Million Repositories

### Current Limitations

| Aspect | Current (100K) | Challenge at 500M |
|--------|---------------|-------------------|
| Rate Limit | 1,000 points/hour | Would take ~4 years with single token! |
| Database | Single PostgreSQL | Tables would be ~50GB+ |
| Crawl Time | ~2-3 hours | Years of continuous crawling |

### Recommended Changes

#### 1. Distributed Crawling

```
┌─────────────────┐     ┌──────────────────┐
│   Coordinator   │────▶│  Task Queue      │
│   (Scheduler)   │     │  (Redis/Kafka)   │
└─────────────────┘     └────────┬─────────┘
                                 │
        ┌────────────────────────┼────────────────────────┐
        │                        │                        │
        ▼                        ▼                        ▼
┌───────────────┐      ┌───────────────┐      ┌───────────────┐
│   Worker 1    │      │   Worker 2    │      │   Worker N    │
│ (GitHub App)  │      │ (GitHub App)  │      │ (GitHub App)  │
└───────────────┘      └───────────────┘      └───────────────┘
```

- Use **GitHub Apps** instead of PATs (10,000+ points/hour each)
- Deploy 50+ GitHub App installations
- Celery/Sidekiq workers processing from Redis queue
- Kubernetes for auto-scaling workers

#### 2. Database Scaling

- **Horizontal partitioning** by owner hash or first letter
- **TimescaleDB** for time-series star history
- **Read replicas** for analytics queries
- **Data archival** for old crawl snapshots

#### 3. Incremental Crawling

```python
# Track last crawl per repository
SELECT id, crawled_at FROM repositories
WHERE crawled_at < NOW() - INTERVAL '24 hours'
ORDER BY star_count DESC  # Prioritize popular repos
LIMIT 10000;
```

- Prioritize recently active repositories
- Use GitHub webhooks for real-time updates
- Implement delta sync for changed data only

#### 4. Cost Optimization

- Store only essential fields (reduce storage 60%)
- Compress historical data
- Use object storage (S3) for snapshots
- CDN for API response caching

---

## Schema Evolution Strategy

### Adding Issues, PRs, Comments, etc.

The `repository_metadata` table provides a flexible extension point:

```sql
-- Example: Add PR with comments
INSERT INTO repository_metadata 
    (repository_id, metadata_type, metadata_id, data)
VALUES 
    ('MDEwOlJl...', 'pull_request', 'PR_123', '{
        "number": 123,
        "title": "Fix bug",
        "state": "open",
        "comments_count": 10,
        "created_at": "2024-01-01T00:00:00Z"
    }');

-- Example: Add comment
INSERT INTO repository_metadata 
    (repository_id, metadata_type, metadata_id, data)
VALUES 
    ('MDEwOlJl...', 'pr_comment', 'IC_456', '{
        "pr_id": "PR_123",
        "body": "LGTM!",
        "author": "octocat",
        "created_at": "2024-01-02T00:00:00Z"
    }');
```

### Efficient Updates for Growing Data

When a PR gets new comments:

```sql
-- Only update the PR's comment_count, not all comments
UPDATE repository_metadata
SET data = jsonb_set(data, '{comments_count}', '20'),
    updated_at = CURRENT_TIMESTAMP
WHERE repository_id = 'MDEwOlJl...' 
  AND metadata_type = 'pull_request'
  AND metadata_id = 'PR_123';

-- Insert only NEW comments
INSERT INTO repository_metadata (repository_id, metadata_type, metadata_id, data)
SELECT ... 
FROM new_comments
ON CONFLICT (repository_id, metadata_type, metadata_id) DO UPDATE SET
    data = EXCLUDED.data,
    updated_at = CURRENT_TIMESTAMP
WHERE repository_metadata.updated_at < EXCLUDED.updated_at;
```

### Suggested Table Structure for Full Expansion

```sql
-- Dedicated tables for high-volume entities
CREATE TABLE issues (
    id VARCHAR(255) PRIMARY KEY,
    repository_id VARCHAR(255) REFERENCES repositories(id),
    number INTEGER NOT NULL,
    state VARCHAR(20),
    title TEXT,
    body TEXT,
    comments_count INTEGER,
    created_at TIMESTAMP,
    updated_at TIMESTAMP,
    crawled_at TIMESTAMP
);

CREATE TABLE pull_requests (
    id VARCHAR(255) PRIMARY KEY,
    repository_id VARCHAR(255) REFERENCES repositories(id),
    number INTEGER NOT NULL,
    state VARCHAR(20),
    title TEXT,
    commits_count INTEGER,
    comments_count INTEGER,
    reviews_count INTEGER,
    created_at TIMESTAMP,
    updated_at TIMESTAMP,
    crawled_at TIMESTAMP
);

CREATE TABLE comments (
    id VARCHAR(255) PRIMARY KEY,
    parent_type VARCHAR(20), -- 'issue' or 'pull_request'
    parent_id VARCHAR(255),
    author VARCHAR(255),
    body TEXT,
    created_at TIMESTAMP,
    updated_at TIMESTAMP
);

CREATE TABLE reviews (
    id VARCHAR(255) PRIMARY KEY,
    pull_request_id VARCHAR(255) REFERENCES pull_requests(id),
    author VARCHAR(255),
    state VARCHAR(20),
    body TEXT,
    submitted_at TIMESTAMP
);

CREATE TABLE ci_checks (
    id VARCHAR(255) PRIMARY KEY,
    pull_request_id VARCHAR(255) REFERENCES pull_requests(id),
    name VARCHAR(255),
    status VARCHAR(20),
    conclusion VARCHAR(20),
    started_at TIMESTAMP,
    completed_at TIMESTAMP
);
```

---

## Rate Limit Reference

| Token Type | Points/Hour | Use Case |
|------------|-------------|----------|
| `GITHUB_TOKEN` (Actions) | 1,000 | CI/CD workflows |
| Personal Access Token | 5,000 | Development/testing |
| GitHub App (per install) | 5,000-12,500 | Production crawling |
| OAuth App | 5,000-10,000 | User-facing apps |

## License

MIT License - see LICENSE file for details.
