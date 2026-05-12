-- ─────────────────────────────────────────────────────────────────────────────
-- init.sql  — runs once when PostgreSQL container first starts
-- ─────────────────────────────────────────────────────────────────────────────

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- trigram fuzzy search
CREATE EXTENSION IF NOT EXISTS unaccent;  -- accent-insensitive search

-- ── Core medicines table ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS medicines (
    id                  SERIAL PRIMARY KEY,
    name                TEXT NOT NULL,
    manufacturer        TEXT,
    price               NUMERIC(10, 2),
    is_discontinued     BOOLEAN DEFAULT FALSE,
    medicine_type       TEXT,                    -- allopathy, ayurvedic, etc.
    pack_size           TEXT,

    -- Compositions (raw strings from dataset, normalised below)
    composition1        TEXT,
    composition2        TEXT,
    composition_full    TEXT GENERATED ALWAYS AS (
                            COALESCE(composition1, '') ||
                            CASE WHEN composition2 IS NOT NULL AND composition2 != ''
                                 THEN ' + ' || composition2 ELSE '' END
                        ) STORED,

    -- Full-text search vector (updated by trigger)
    name_ts             TSVECTOR,
    composition_ts      TSVECTOR,

    -- Embedding for semantic name search (384-dim MiniLM)
    name_embedding      VECTOR(384),

    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW(),

    CONSTRAINT uq_medicine_name_comp UNIQUE (name, composition1)
);

-- ── Symptom → medicine mapping ────────────────────────────────────────────────
-- Populated by the ingest script using LLM or rule-based extraction.
-- Future APIs / datasets just INSERT rows here.
CREATE TABLE IF NOT EXISTS symptom_vectors (
    id              SERIAL PRIMARY KEY,
    medicine_id     INT NOT NULL REFERENCES medicines(id) ON DELETE CASCADE,
    symptom_text    TEXT NOT NULL,
    embedding       VECTOR(384) NOT NULL
);

-- ── Data source registry (future-proof for multiple datasets / APIs) ──────────
CREATE TABLE IF NOT EXISTS data_sources (
    id          SERIAL PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,   -- "kaggle_az", "rxnorm", "openfda" …
    description TEXT,
    last_synced TIMESTAMPTZ,
    record_count INT DEFAULT 0
);

-- ─────────────────────────────────────────────────────────────────────────────
-- INDEXES
-- ─────────────────────────────────────────────────────────────────────────────

-- Full-text on name
CREATE INDEX IF NOT EXISTS idx_medicine_name_ts
    ON medicines USING GIN (name_ts);

-- Full-text on composition
CREATE INDEX IF NOT EXISTS idx_medicine_comp_ts
    ON medicines USING GIN (composition_ts);

-- Trigram fuzzy on name (typo-tolerant)
CREATE INDEX IF NOT EXISTS idx_medicine_name_trgm
    ON medicines USING GIN (name gin_trgm_ops);

-- Trigram fuzzy on composition1 (salt lookup)
CREATE INDEX IF NOT EXISTS idx_comp1_trgm
    ON medicines USING GIN (composition1 gin_trgm_ops);

-- ANN vector index on name embeddings (IVFFlat)
-- lists=100 is good up to ~1M rows; increase for larger sets
CREATE INDEX IF NOT EXISTS idx_name_embedding_ivf
    ON medicines USING ivfflat (name_embedding vector_cosine_ops)
    WITH (lists = 100);

-- ANN vector index on symptom embeddings
CREATE INDEX IF NOT EXISTS idx_symptom_embedding_ivf
    ON symptom_vectors USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

-- Discontinue filter (common WHERE clause)
CREATE INDEX IF NOT EXISTS idx_medicine_active
    ON medicines (is_discontinued)
    WHERE is_discontinued = FALSE;

-- ─────────────────────────────────────────────────────────────────────────────
-- TRIGGER: keep tsvector columns in sync
-- ─────────────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION update_medicine_tsvectors()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.name_ts := to_tsvector('english', COALESCE(NEW.name, ''));
    NEW.composition_ts :=
        to_tsvector('english',
            COALESCE(NEW.composition1, '') || ' ' ||
            COALESCE(NEW.composition2, ''));
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_medicine_tsvectors ON medicines;
CREATE TRIGGER trg_medicine_tsvectors
    BEFORE INSERT OR UPDATE ON medicines
    FOR EACH ROW EXECUTE FUNCTION update_medicine_tsvectors();

-- ─────────────────────────────────────────────────────────────────────────────
-- Seed data source registry
-- ─────────────────────────────────────────────────────────────────────────────
INSERT INTO data_sources (name, description)
VALUES ('kaggle_az', 'A-Z Indian medicines dataset from Kaggle (~254K records)')
ON CONFLICT (name) DO NOTHING;

-- ── PubMed clinical evidence (added by ingest_pubmed.py) ─────────────────────
CREATE TABLE IF NOT EXISTS medicine_evidence (
    id           SERIAL PRIMARY KEY,
    medicine_id  INT NOT NULL REFERENCES medicines(id) ON DELETE CASCADE,
    pubmed_id    TEXT,
    title        TEXT,
    abstract     TEXT,
    year         TEXT,
    source       TEXT DEFAULT 'pubmed',
    created_at   TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_evidence_medicine
    ON medicine_evidence (medicine_id);

INSERT INTO data_sources (name, description)
VALUES ('pubmed', 'PubMed clinical evidence via NCBI E-utilities API')
ON CONFLICT (name) DO NOTHING;