"""initial schema

Revision ID: 521c9f416774
Revises:
Create Date: 2026-05-13 12:33:33.742790

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "521c9f416774"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ─────────────────────────────────────────────
    # Extensions
    # ─────────────────────────────────────────────
    op.execute("""
    CREATE EXTENSION IF NOT EXISTS vector;
    """)

    op.execute("""
    CREATE EXTENSION IF NOT EXISTS pg_trgm;
    """)

    op.execute("""
    CREATE EXTENSION IF NOT EXISTS unaccent;
    """)

    # ─────────────────────────────────────────────
    # medicines
    # ─────────────────────────────────────────────
    op.execute("""
    CREATE TABLE IF NOT EXISTS medicines (
        id SERIAL PRIMARY KEY,

        name TEXT NOT NULL,
        manufacturer TEXT,

        price NUMERIC(10, 2),

        is_discontinued BOOLEAN DEFAULT FALSE,

        medicine_type TEXT,
        pack_size TEXT,

        composition1 TEXT,
        composition2 TEXT,

        composition_full TEXT GENERATED ALWAYS AS (
            COALESCE(composition1, '') ||
            CASE
                WHEN composition2 IS NOT NULL
                AND composition2 != ''
                THEN ' + ' || composition2
                ELSE ''
            END
        ) STORED,

        name_ts TSVECTOR,
        composition_ts TSVECTOR,

        name_embedding VECTOR(384),

        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW(),

        CONSTRAINT uq_medicine_name_comp
        UNIQUE (name, composition1)
    );
    """)

    # ─────────────────────────────────────────────
    # symptom_vectors
    # ─────────────────────────────────────────────
    op.execute("""
    CREATE TABLE IF NOT EXISTS symptom_vectors (
        id SERIAL PRIMARY KEY,

        medicine_id INT NOT NULL
            REFERENCES medicines(id)
            ON DELETE CASCADE,

        symptom_text TEXT NOT NULL,

        embedding VECTOR(384) NOT NULL
    );
    """)

    # ─────────────────────────────────────────────
    # data_sources
    # ─────────────────────────────────────────────
    op.execute("""
    CREATE TABLE IF NOT EXISTS data_sources (
        id SERIAL PRIMARY KEY,

        name TEXT UNIQUE NOT NULL,

        description TEXT,

        last_synced TIMESTAMPTZ,

        record_count INT DEFAULT 0
    );
    """)

    # ─────────────────────────────────────────────
    # medicine_evidence
    # ─────────────────────────────────────────────
    op.execute("""
    CREATE TABLE IF NOT EXISTS medicine_evidence (
        id SERIAL PRIMARY KEY,

        medicine_id INT NOT NULL
            REFERENCES medicines(id)
            ON DELETE CASCADE,

        pubmed_id TEXT,
        title TEXT,
        abstract TEXT,
        year TEXT,

        source TEXT DEFAULT 'pubmed',

        created_at TIMESTAMPTZ DEFAULT NOW()
    );
    """)

    # ─────────────────────────────────────────────
    # Indexes
    # ─────────────────────────────────────────────

    op.execute("""
    CREATE INDEX IF NOT EXISTS idx_medicine_name_ts
        ON medicines
        USING GIN (name_ts);
    """)

    op.execute("""
    CREATE INDEX IF NOT EXISTS idx_medicine_comp_ts
        ON medicines
        USING GIN (composition_ts);
    """)

    op.execute("""
    CREATE INDEX IF NOT EXISTS idx_medicine_name_trgm
        ON medicines
        USING GIN (name gin_trgm_ops);
    """)

    op.execute("""
    CREATE INDEX IF NOT EXISTS idx_comp1_trgm
        ON medicines
        USING GIN (composition1 gin_trgm_ops);
    """)

    op.execute("""
    CREATE INDEX IF NOT EXISTS idx_name_embedding_ivf
        ON medicines
        USING ivfflat (name_embedding vector_cosine_ops)
        WITH (lists = 100);
    """)

    op.execute("""
    CREATE INDEX IF NOT EXISTS idx_symptom_embedding_ivf
        ON symptom_vectors
        USING ivfflat (embedding vector_cosine_ops)
        WITH (lists = 100);
    """)

    op.execute("""
    CREATE INDEX IF NOT EXISTS idx_medicine_active
        ON medicines (is_discontinued)
        WHERE is_discontinued = FALSE;
    """)

    op.execute("""
    CREATE INDEX IF NOT EXISTS idx_evidence_medicine
        ON medicine_evidence (medicine_id);
    """)

    # ─────────────────────────────────────────────
    # Trigger function
    # ─────────────────────────────────────────────
    op.execute("""
    CREATE OR REPLACE FUNCTION update_medicine_tsvectors()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    AS $$
    BEGIN
        NEW.name_ts :=
            to_tsvector(
                'english',
                COALESCE(NEW.name, '')
            );

        NEW.composition_ts :=
            to_tsvector(
                'english',
                COALESCE(NEW.composition1, '') || ' ' ||
                COALESCE(NEW.composition2, '')
            );

        NEW.updated_at := NOW();

        RETURN NEW;
    END;
    $$;
    """)

    op.execute("""
    CREATE TRIGGER trg_medicine_tsvectors
        BEFORE INSERT OR UPDATE
        ON medicines
        FOR EACH ROW
        EXECUTE FUNCTION update_medicine_tsvectors();
    """)

    # ─────────────────────────────────────────────
    # Seed data
    # ─────────────────────────────────────────────
    op.execute("""
    INSERT INTO data_sources (name, description)
    VALUES (
        'kaggle_az',
        'A-Z Indian medicines dataset from Kaggle (~254K records)'
    )
    ON CONFLICT (name) DO NOTHING;
    """)

    op.execute("""
    INSERT INTO data_sources (name, description)
    VALUES (
        'pubmed',
        'PubMed clinical evidence via NCBI E-utilities API'
    )
    ON CONFLICT (name) DO NOTHING;
    """)


def downgrade() -> None:
    # ─────────────────────────────────────────────
    # Triggers / functions
    # ─────────────────────────────────────────────
    op.execute("""
    DROP TRIGGER IF EXISTS trg_medicine_tsvectors
    ON medicines;
    """)

    op.execute("""
    DROP FUNCTION IF EXISTS update_medicine_tsvectors;
    """)

    # ─────────────────────────────────────────────
    # Tables
    # ─────────────────────────────────────────────
    op.execute("""
    DROP TABLE IF EXISTS medicine_evidence CASCADE;
    """)

    op.execute("""
    DROP TABLE IF EXISTS symptom_vectors CASCADE;
    """)

    op.execute("""
    DROP TABLE IF EXISTS data_sources CASCADE;
    """)

    op.execute("""
    DROP TABLE IF EXISTS medicines CASCADE;
    """)

    # ─────────────────────────────────────────────
    # Extensions
    # ─────────────────────────────────────────────
    op.execute("""
    DROP EXTENSION IF EXISTS unaccent;
    """)

    op.execute("""
    DROP EXTENSION IF EXISTS pg_trgm;
    """)

    op.execute("""
    DROP EXTENSION IF EXISTS vector;
    """)
