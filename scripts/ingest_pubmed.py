#!/usr/bin/env python3
"""
ingest_pubmed.py — Fetch clinical evidence from PubMed for each medicine
and store embeddings in medicine_evidence + symptom_vectors tables.

Usage:
    # Fetch for top 1000 medicines (by name popularity — safe starting point)
    python scripts/ingest_pubmed.py --limit 1000

    # Fetch for a specific medicine
    python scripts/ingest_pubmed.py --medicine "Paracetamol"

    # Resume interrupted run (skips medicines already in medicine_evidence)
    python scripts/ingest_pubmed.py --limit 1000 --skip-existing

PubMed rate limits:
    3 req/sec without API key  (default — safe)
    10 req/sec with API key    (set PUBMED_API_KEY in .env)

Runtime estimate:
    ~1000 medicines × 3 abstracts × 0.4s/req ≈ 20 minutes
"""
import sys
import os
import time
import argparse
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests
import psycopg2
from pgvector.psycopg2 import register_vector

sys.path.insert(0, "/project")
from app.config import get_settings
from app.nlp.embedder import encode_batch

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

settings = get_settings()

# ── PubMed E-utilities base URLs ──────────────────────────────────────────────
ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH  = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

# Pause between requests — stays within free tier (3 req/sec)
REQUEST_DELAY = 0.4   # seconds; reduce to 0.12 if you have an API key


def get_api_key() -> str | None:
    return os.environ.get("PUBMED_API_KEY") or None


def pubmed_search(query: str, max_results: int = 5) -> list[str]:
    """Search PubMed → return list of PMIDs."""
    params = {
        "db": "pubmed",
        "term": query,
        "retmode": "json",
        "retmax": max_results,
        "sort": "relevance",
    }
    api_key = get_api_key()
    if api_key:
        params["api_key"] = api_key

    try:
        r = requests.get(ESEARCH, params=params, timeout=10)
        r.raise_for_status()
        ids = r.json().get("esearchresult", {}).get("idlist", [])
        time.sleep(REQUEST_DELAY)
        return ids
    except Exception as e:
        logger.warning(f"PubMed search failed for '{query}': {e}")
        return []


def pubmed_fetch_abstracts(pmids: list[str]) -> list[dict]:
    """Fetch full article data for a list of PMIDs → list of dicts."""
    if not pmids:
        return []

    params = {
        "db": "pubmed",
        "id": ",".join(pmids),
        "retmode": "xml",
        "rettype": "abstract",
    }
    api_key = get_api_key()
    if api_key:
        params["api_key"] = api_key

    try:
        r = requests.get(EFETCH, params=params, timeout=15)
        r.raise_for_status()
        time.sleep(REQUEST_DELAY)
        return _parse_pubmed_xml(r.text)
    except Exception as e:
        logger.warning(f"PubMed fetch failed for PMIDs {pmids}: {e}")
        return []


def _parse_pubmed_xml(xml_text: str) -> list[dict]:
    """Parse PubMed XML response → list of {pmid, title, abstract, year}."""
    articles = []
    try:
        root = ET.fromstring(xml_text)
        for article in root.findall(".//PubmedArticle"):
            pmid_el = article.find(".//PMID")
            title_el = article.find(".//ArticleTitle")
            abstract_els = article.findall(".//AbstractText")
            year_el = article.find(".//PubDate/Year")

            pmid     = pmid_el.text if pmid_el is not None else ""
            title    = title_el.text if title_el is not None else ""
            abstract = " ".join(
                (el.text or "") for el in abstract_els if el.text
            ).strip()
            year     = year_el.text if year_el is not None else ""

            # Skip articles with no abstract (often just reviews or editorials)
            if not abstract or len(abstract) < 80:
                continue

            articles.append({
                "pmid": pmid,
                "title": title,
                "abstract": abstract,
                "year": year,
            })
    except ET.ParseError as e:
        logger.warning(f"XML parse error: {e}")
    return articles


def extract_indications(abstract: str) -> list[str]:
    """
    Simple rule-based extraction of indication phrases from an abstract.
    Returns up to 5 short indication strings to embed as symptom vectors.

    This is intentionally simple — a future version could use an LLM
    (call the Anthropic API) for better extraction.
    """
    indication_patterns = [
        r"(?:treatment|treatment of|used (?:for|in|to treat))\s+([^\.;,]{4,60})",
        r"(?:indicated for|indication[s]? (?:include|for))\s+([^\.;,]{4,60})",
        r"(?:effective (?:against|for|in))\s+([^\.;,]{4,60})",
        r"(?:relief of|reduces?|alleviates?)\s+([^\.;,]{4,60})",
        r"(?:patients? with|for patients? (?:with|suffering from))\s+([^\.;,]{4,60})",
    ]
    found = []
    for pattern in indication_patterns:
        matches = re.findall(pattern, abstract, re.IGNORECASE)
        for m in matches:
            cleaned = m.strip().rstrip(".,;")
            if 4 < len(cleaned) < 80:
                found.append(cleaned)
        if len(found) >= 5:
            break
    # Deduplicate while preserving order
    seen = set()
    unique = []
    for f in found:
        key = f.lower()[:30]
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique[:5]


def ensure_tables(conn) -> None:
    """Create medicine_evidence table if it doesn't exist yet."""
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS medicine_evidence (
                id           SERIAL PRIMARY KEY,
                medicine_id  INT NOT NULL REFERENCES medicines(id) ON DELETE CASCADE,
                pubmed_id    TEXT,
                title        TEXT,
                abstract     TEXT,
                year         TEXT,
                source       TEXT DEFAULT 'pubmed',
                created_at   TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_evidence_medicine
            ON medicine_evidence (medicine_id)
        """)
        # Register PubMed as a data source
        cur.execute("""
            INSERT INTO data_sources (name, description)
            VALUES ('pubmed', 'PubMed clinical evidence via NCBI E-utilities API')
            ON CONFLICT (name) DO NOTHING
        """)
    conn.commit()


def get_medicines(conn, limit: int, skip_existing: bool, specific: str | None) -> list[dict]:
    """Fetch medicines to process from the DB."""
    with conn.cursor() as cur:
        if specific:
            cur.execute("""
                SELECT id, name, composition1, composition2
                FROM medicines
                WHERE name ILIKE %s OR composition1 ILIKE %s
                LIMIT 50
            """, (f"%{specific}%", f"%{specific}%"))
        elif skip_existing:
            cur.execute("""
                SELECT m.id, m.name, m.composition1, m.composition2
                FROM medicines m
                WHERE NOT EXISTS (
                    SELECT 1 FROM medicine_evidence e WHERE e.medicine_id = m.id
                )
                AND m.composition1 IS NOT NULL
                ORDER BY m.id
                LIMIT %s
            """, (limit,))
        else:
            cur.execute("""
                SELECT id, name, composition1, composition2
                FROM medicines
                WHERE composition1 IS NOT NULL
                ORDER BY id
                LIMIT %s
            """, (limit,))
        rows = cur.fetchall()
    return [{"id": r[0], "name": r[1], "comp1": r[2], "comp2": r[3]} for r in rows]


def process_medicine(conn, med: dict, dry_run: bool = False) -> int:
    """
    Fetch PubMed articles for one medicine, store evidence + embeddings.
    Returns number of articles stored.
    """
    # Build search queries — use the generic salt name (more results than brand)
    salt = med["comp1"] or med["name"]
    # Strip dosage like "500mg" from salt name for better PubMed results
    salt_clean = re.sub(r"\s*\(?\d+(\.\d+)?\s*(mg|mcg|g|ml|iu)\b\)?", "", salt, flags=re.IGNORECASE).strip()

    queries = [
        f"{salt_clean} clinical trial",
        f"{salt_clean} indications treatment",
    ]
    if med["comp2"]:
        comp2_clean = re.sub(r"\s*\(?\d+(\.\d+)?\s*(mg|mcg|g|ml|iu)\b\)?", "", med["comp2"], flags=re.IGNORECASE).strip()
        queries.append(f"{salt_clean} {comp2_clean} combination therapy")

    all_pmids: list[str] = []
    for q in queries:
        pmids = pubmed_search(q, max_results=3)
        all_pmids.extend(pmids)

    # Deduplicate
    all_pmids = list(dict.fromkeys(all_pmids))[:6]

    if not all_pmids:
        logger.debug(f"  No PubMed results for {med['name']}")
        return 0

    articles = pubmed_fetch_abstracts(all_pmids)
    if not articles:
        return 0

    if dry_run:
        logger.info(f"  [DRY RUN] Would store {len(articles)} articles for {med['name']}")
        for a in articles:
            logger.info(f"    PMID {a['pmid']}: {a['title'][:60]}...")
        return len(articles)

    # Store articles + build symptom vectors
    texts_to_embed: list[str] = []
    article_refs: list[int] = []  # index back to articles list

    with conn.cursor() as cur:
        for article in articles:
            cur.execute("""
                INSERT INTO medicine_evidence
                    (medicine_id, pubmed_id, title, abstract, year, source)
                VALUES (%s, %s, %s, %s, %s, 'pubmed')
                ON CONFLICT DO NOTHING
                RETURNING id
            """, (med["id"], article["pmid"], article["title"], article["abstract"], article["year"]))
            row = cur.fetchone()
            if not row:
                continue  # duplicate, skip

            # Extract indication phrases to embed as symptom vectors
            indications = extract_indications(article["abstract"])
            if not indications:
                # Fall back to first 300 chars of abstract
                indications = [article["abstract"][:300]]

            for ind in indications:
                texts_to_embed.append(ind)
                article_refs.append(med["id"])

    conn.commit()

    # Batch embed all extracted indications
    if texts_to_embed:
        embeddings = encode_batch(texts_to_embed)
        with conn.cursor() as cur:
            for text, med_id, emb in zip(texts_to_embed, article_refs, embeddings):
                cur.execute("""
                    INSERT INTO symptom_vectors (medicine_id, symptom_text, embedding)
                    VALUES (%s, %s, %s)
                """, (med_id, text, emb))
        conn.commit()

    return len(articles)


def update_data_source(conn, total: int) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE data_sources
            SET last_synced = %s, record_count = %s
            WHERE name = 'pubmed'
        """, (datetime.now(timezone.utc), total))
    conn.commit()


def main():
    parser = argparse.ArgumentParser(description="Ingest PubMed clinical evidence")
    parser.add_argument("--limit", type=int, default=500, help="Max medicines to process")
    parser.add_argument("--medicine", type=str, help="Process a specific medicine name/salt")
    parser.add_argument("--skip-existing", action="store_true", help="Skip medicines already in DB")
    parser.add_argument("--dry-run", action="store_true", help="Fetch but don't write to DB")
    args = parser.parse_args()

    conn = psycopg2.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_db,
        user=settings.postgres_user,
        password=settings.postgres_password,
    )
    register_vector(conn)
    logger.info("Connected to PostgreSQL ✓")

    ensure_tables(conn)

    medicines = get_medicines(conn, args.limit, args.skip_existing, args.medicine)
    logger.info(f"Processing {len(medicines)} medicines...")

    total_articles = 0
    for i, med in enumerate(medicines, 1):
        logger.info(f"[{i}/{len(medicines)}] {med['name']} ({med['comp1']})")
        count = process_medicine(conn, med, dry_run=args.dry_run)
        total_articles += count
        if count:
            logger.info(f"  → stored {count} articles")

        # Progress checkpoint every 50
        if i % 50 == 0:
            logger.info(f"Progress: {i}/{len(medicines)} medicines, {total_articles} articles total")

    if not args.dry_run:
        update_data_source(conn, total_articles)

    conn.close()
    logger.info(f"Done ✓  {total_articles} PubMed articles ingested")


if __name__ == "__main__":
    main()