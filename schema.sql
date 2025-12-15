-- GitHub Crawler Database Schema
-- Designed for efficient updates and future extensibility

-- Main repositories table (efficient for updates)
CREATE TABLE IF NOT EXISTS repositories (
    id VARCHAR(255) PRIMARY KEY,           -- GitHub node_id (stable identifier)
    owner VARCHAR(255) NOT NULL,
    name VARCHAR(255) NOT NULL,
    full_name VARCHAR(512) NOT NULL,
    star_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    crawled_at TIMESTAMP NOT NULL,
    
    -- Constraints
    CONSTRAINT unique_full_name UNIQUE (full_name)
);

-- Indexes for efficient querying
CREATE INDEX IF NOT EXISTS idx_repositories_star_count ON repositories(star_count DESC);
CREATE INDEX IF NOT EXISTS idx_repositories_updated_at ON repositories(updated_at);
CREATE INDEX IF NOT EXISTS idx_repositories_owner ON repositories(owner);

-- Optional: For future metadata expansion (issues, PRs, comments, etc.)
CREATE TABLE IF NOT EXISTS repository_metadata (
    id SERIAL PRIMARY KEY,
    repository_id VARCHAR(255) REFERENCES repositories(id) ON DELETE CASCADE,
    metadata_type VARCHAR(50) NOT NULL,  -- 'issue', 'pr', 'commit', 'comment', 'review', 'ci_check'
    metadata_id VARCHAR(255) NOT NULL,   -- GitHub node_id of the metadata item
    data JSONB NOT NULL,                 -- Flexible JSON storage for any metadata
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    
    CONSTRAINT unique_metadata UNIQUE (repository_id, metadata_type, metadata_id)
);

CREATE INDEX IF NOT EXISTS idx_metadata_type ON repository_metadata(metadata_type);
CREATE INDEX IF NOT EXISTS idx_metadata_repo ON repository_metadata(repository_id);
CREATE INDEX IF NOT EXISTS idx_metadata_updated ON repository_metadata(updated_at);

-- Example efficient update query for new comments:
-- INSERT INTO repository_metadata (repository_id, metadata_type, metadata_id, data)
-- VALUES (...)
-- ON CONFLICT (repository_id, metadata_type, metadata_id) DO UPDATE SET
--     data = EXCLUDED.data,
--     updated_at = CURRENT_TIMESTAMP
-- WHERE repository_metadata.updated_at < EXCLUDED.updated_at;
