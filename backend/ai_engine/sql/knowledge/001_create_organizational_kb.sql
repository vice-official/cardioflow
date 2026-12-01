CREATE TABLE IF NOT EXISTS organizational_kb (
    source TEXT PRIMARY KEY,
    embedding_version TEXT NOT NULL,
    embedding vector(256) NOT NULL
);
