#!/usr/bin/env python3
"""
ingest.py — Load the Kaggle A-Z medicines CSV into PostgreSQL.

Usage:
    python scripts/ingest.py --csv data/raw/A_Z_medicines_dataset_of_India.csv

What it does:
  1. Reads the CSV in chunks
  2. Cleans / normalises columns
  3. Inserts into medicines table (upsert on name + composition1)
  4. Generates name embeddings via SentenceTransformer
  5. Updates the data_sources registry

Run time on 254K rows: ~15–25 minutes (embedding generation is the bottleneck).
Set --skip-embeddings to just load the data fast, then run embed separately.
"""

import sys
import os
import argparse
import logging
import re
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from pgvector.psycopg2 import register_vector
import psycopg2
from psycopg2.extras import execute_batch

# PYTHONPATH=/project is set in the container; no manual path manipulation needed.
# When running locally outside Docker: export PYTHONPATH=$(pwd) first.
from app.config import get_settings
from app.nlp.embedder import encode_batch

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

settings = get_settings()
CHUNK_SIZE = 1000


def clean_text(val) -> str | None:
    if pd.isna(val) or str(val).strip() in ("", "nan"):
        return None
    return str(val).strip()


def clean_bool(val) -> bool:
    if pd.isna(val):
        return False
    return str(val).strip().upper() in ("TRUE", "1", "YES")


def clean_price(val) -> float | None:
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def load_csv(path: str) -> pd.DataFrame:
    logger.info(f"Reading CSV: {path}")
    df = pd.read_csv(path, encoding="utf-8", low_memory=False)
    logger.info(f"Loaded {len(df):,} rows, columns: {list(df.columns)}")
    return df


def normalise_df(df: pd.DataFrame) -> pd.DataFrame:
    """Map Kaggle column names → our schema columns."""
    rename = {
        "name": "name",
        "price(₹)": "price",
        "Is_discontinued": "is_discontinued",
        "manufacturer_name": "manufacturer",
        "type": "medicine_type",
        "pack_size_label": "pack_size",
        "short_composition1": "composition1",
        "short_composition2": "composition2",
    }
    df = df.rename(columns=rename)

    df["name"] = df["name"].apply(clean_text)
    df["manufacturer"] = df["manufacturer"].apply(clean_text)
    df["medicine_type"] = df["medicine_type"].apply(clean_text)
    df["pack_size"] = df["pack_size"].apply(clean_text)
    df["composition1"] = df["composition1"].apply(clean_text)
    df["composition2"] = df["composition2"].apply(clean_text)
    df["is_discontinued"] = df["is_discontinued"].apply(clean_bool)
    df["price"] = df["price"].apply(clean_price)

    # Drop rows with no name
    df = df[df["name"].notna()].reset_index(drop=True)
    logger.info(f"After cleaning: {len(df):,} valid rows")
    return df


def upsert_batch(conn, rows: list[dict]) -> int:
    """Upsert a batch of medicine dicts. Returns inserted/updated count."""
    if not rows:
        return 0
    sql = """
        INSERT INTO medicines
            (name, manufacturer, price, is_discontinued, medicine_type,
             pack_size, composition1, composition2)
        VALUES
            (%(name)s, %(manufacturer)s, %(price)s, %(is_discontinued)s,
             %(medicine_type)s, %(pack_size)s, %(composition1)s, %(composition2)s)
        ON CONFLICT (name, composition1) DO NOTHING
    """
    with conn.cursor() as cur:
        execute_batch(cur, sql, rows)
    conn.commit()
    return len(rows)


def add_name_embeddings(conn, batch_size: int = 500, skip_existing: bool = True) -> int:
    """Generate and store name embeddings for all medicines."""
    logger.info("Generating name embeddings...")

    with conn.cursor() as cur:
        if skip_existing:
            cur.execute(
                "SELECT id, name FROM medicines WHERE name_embedding IS NULL ORDER BY id"
            )
        else:
            cur.execute("SELECT id, name FROM medicines ORDER BY id")
        rows = cur.fetchall()

    logger.info(f"  {len(rows):,} medicines need embeddings")
    total = 0

    update_sql = "UPDATE medicines SET name_embedding = %s WHERE id = %s"

    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        ids = [r[0] for r in batch]
        names = [r[1] for r in batch]

        vecs = encode_batch(names)

        # Batch the updates
        update_data = [(vec, med_id) for med_id, vec in zip(ids, vecs)]
        with conn.cursor() as cur:
            execute_batch(cur, update_sql, update_data)
        
        conn.commit()
        total += len(batch)

        if total % 5000 == 0 or total == len(rows):
            logger.info(f"  Embedded {total:,} / {len(rows):,}")

    logger.info(f"Embeddings done: {total:,} medicines updated")
    return total


def update_data_source(conn, record_count: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE data_sources
            SET last_synced = %s, record_count = %s
            WHERE name = 'kaggle_az'
        """,
            (datetime.now(timezone.utc), record_count),
        )
    conn.commit()


def main():
    parser = argparse.ArgumentParser(description="Ingest medicine CSV into PostgreSQL")
    parser.add_argument("--csv", required=True, help="Path to CSV file")
    parser.add_argument(
        "--skip-embeddings",
        action="store_true",
        help="Skip embedding generation (fast load)",
    )
    args = parser.parse_args()

    if not os.path.exists(args.csv):
        logger.error(f"CSV not found: {args.csv}")
        sys.exit(1)

    # Raw psycopg2 connection for bulk inserts
    conn = psycopg2.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_db,
        user=settings.postgres_user,
        password=settings.postgres_password,
    )
    register_vector(conn)
    logger.info("Connected to PostgreSQL ✓")

    df = load_csv(args.csv)
    df = normalise_df(df)

    # Insert in chunks
    total_inserted = 0
    records = df.to_dict("records")
    for i in range(0, len(records), CHUNK_SIZE):
        chunk = records[i : i + CHUNK_SIZE]
        inserted = upsert_batch(conn, chunk)
        total_inserted += inserted
        if total_inserted % 10000 == 0:
            logger.info(f"  Inserted {total_inserted:,} rows...")

    logger.info(f"Ingestion complete: {total_inserted:,} rows")

    if not args.skip_embeddings:
        add_name_embeddings(conn)

    update_data_source(conn, total_inserted)
    conn.close()
    logger.info("Done ✓")


if __name__ == "__main__":
    main()
