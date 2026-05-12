# MedFind — Medicine Recommender System

A high-throughput medicine recommendation engine backed by **PostgreSQL + pgvector**, **Redis**, and **Sentence Transformers**. Serves composition-based alternatives and symptom-based discovery for 254,000+ Indian medicines.

---

## Quick start (3 commands)

```bash
# 1. Copy env and configure passwords
cp .env.example .env

# 2. Start all services
docker compose up -d --build

# 3. Load the dataset (run once — takes ~20 min for embeddings)
docker compose exec api python scripts/ingest.py \
  --csv data/raw/A_Z_medicines_dataset_of_India.csv
```

''' docker compose exec -e PYTHONPATH=/project api python scripts/ingest.py --csv data/raw/A_Z_medicines_dataset_of_India.csv --skip-embeddings'''

:
if not pasted before : """ docker compose cp data/raw/A_Z_medicines_dataset_of_India.csv api:/project/data/raw/A_Z_medicines_dataset_of_India.csv"""

Frontend: http://localhost:3000  
API docs: http://localhost:8000/docs  
Health:   http://localhost:8000/health  

---

## Architecture

```
Browser → Nginx (port 3000)
             │
             ├── /api/* → FastAPI (port 8000) ──→ Redis (cache)
             │                 │
             │                 ├── Composition match ──→ PostgreSQL
             │                 ├── Vector search ──────→ pgvector (in PostgreSQL)
             │                 └── NLP embed ──────────→ SentenceTransformer (in-memory)
             │
             └── /* → static HTML/JS
```

---

## How the recommender works

### 1. Query classification

Every search query is classified before hitting the database:

| Input | Classified as | Strategy |
|---|---|---|
| `"Dolo 650"` | `medicine_name` | trigram name search → composition match |
| `"Paracetamol 500mg"` | `salt` | ingredient full-text search |
| `"fever and headache"` | `symptom` | pgvector cosine similarity |

### 2. Composition matching (fast path — SQL only)

For medicine name queries:
1. Find the seed medicine by **trigram similarity** (handles typos)
2. Extract its salt names (strip dosage: `"Paracetamol (500mg)"` → `"Paracetamol"`)
3. Query all medicines whose `composition_ts` tsvector contains that salt
4. Rank by composition similarity score, then by price ascending (favouring generics)

**Indexes used:**
- `idx_medicine_name_trgm` — GIN trigram index for fuzzy name matching
- `idx_medicine_comp_ts` — GIN tsvector index for fast composition full-text
- `idx_comp1_trgm` — trigram on composition1 for salt similarity scoring

### 3. Semantic / vector search

For symptom queries (and as a fallback for names):
1. Encode query → 384-dimensional vector via **all-MiniLM-L6-v2**
2. Run `<=>` cosine distance query on `symptom_vectors` table (pgvector)
3. IVFFlat approximate nearest-neighbour index returns results in ~10ms

The symptom embeddings are built during ingestion from the medicine's `uses` field (or future datasets with indication data).

### 4. Scoring & ranking

Results from composition + semantic paths are merged:

```
final_score = 0.50 × composition_score
            + 0.30 × symptom_score
            + 0.20 × semantic_score
```

Weights are tunable via `.env`. Deduplication: if a medicine appears in both paths, the **maximum** score from each dimension is kept.

### 5. Redis caching

Every unique `(query, limit, include_discontinued)` combination is cached for 24 hours.  
Cache key: `rec:{sha256(canonical_query)[:16]}`  
A typical top-1000 query set will absorb ~70–80% of traffic from cache.

FLUSH it:
"docker compose exec redis redis-cli -a redispassword FLUSHDB"

---

## How Redis works in this system

```
Request arrives
    │
    ▼
Redis.GET "rec:4a7f2b9c..."
    │
    ├── HIT  → return JSON immediately (~1ms)
    │
    └── MISS → run DB query → cache result → return
```

Redis is configured with:
- `maxmemory 512mb` — evicts least-recently-used keys when full
- `allkeys-lru` eviction policy — automatically drops stale results
- Persistence via AOF log (`/data` volume) — survives container restarts

---

## How the database is structured

```sql
medicines           — core table (254K rows from Kaggle CSV)
symptom_vectors     — pgvector embeddings per medicine-symptom pair
data_sources        — registry of ingested datasets (future-proof)
```

### Key columns on `medicines`

| Column | Purpose | Why it matters |
|---|---|---|
| `composition1` | Primary active ingredient + dosage | Core of all composition matching |
| `composition2` | Secondary ingredient (combo drugs) | Enables multi-salt matching |
| `composition_ts` | tsvector (auto-updated by trigger) | Fast full-text search on salts |
| `name_ts` | tsvector on medicine name | Full-text name search fallback |
| `name_embedding` | 384-dim vector | Semantic name similarity |
| `is_discontinued` | Boolean | Filtered out by default |
| `price` | MRP in ₹ | Used for generic preference ranking |

---

## Which medicine fields matter for the recommender

### Critical (system breaks without these)
- **`composition1`** — the primary salt. Everything depends on this. Without it, composition matching returns nothing.
- **`name`** — the brand/generic name. Required for trigram search.

### Important (degrades quality without these)
- **`composition2`** — for combination drugs (e.g. Amoxycillin + Clavulanic Acid). Missing this means combo drugs match poorly.
- **`price`** — used to prefer cheaper generics in ranking. Missing = no price-based ranking.
- **`is_discontinued`** — if missing, discontinued drugs pollute results.

### Enhances results (nice to have)
- **`medicine_type`** — allopathy / ayurvedic / homeopathic. Enables type filtering.
- **`manufacturer`** — shown in UI, no ranking impact.
- **`pack_size`** — display only.

### For symptom search (requires extra ingestion step)
- **`uses` / indications** — not in the Kaggle CSV. Future datasets (RxNorm, OpenFDA) provide this. The `symptom_vectors` table is designed to receive this data when available.

---

## Docker commands

```bash
# Start everything
docker compose up -d

# Start and rebuild (after code changes)
docker compose up -d --build

# View all running containers
docker compose ps

# Stream API logs
docker compose logs -f api

# Stream all logs
docker compose logs -f

# Stop everything (data preserved)
docker compose down

# Stop and wipe all data (DESTRUCTIVE)
docker compose down -v

# Restart only the API (e.g. after .env change)
docker compose restart api

# Run a one-off command in the API container
docker compose exec api python -c "from app.nlp.embedder import load_model; load_model()"
```

---

## Database commands

```bash
# Open PostgreSQL shell
docker compose exec db psql -U meduser -d meddb

# Check row count
docker compose exec db psql -U meduser -d meddb \
  -c "SELECT COUNT(*) FROM medicines;"

# Check index usage
docker compose exec db psql -U meduser -d meddb \
  -c "SELECT schemaname, tablename, indexname FROM pg_indexes WHERE tablename='medicines';"

# Check medicines with no embedding yet
docker compose exec db psql -U meduser -d meddb \
  -c "SELECT COUNT(*) FROM medicines WHERE name_embedding IS NULL;"

# Check which data sources have been loaded
docker compose exec db psql -U meduser -d meddb \
  -c "SELECT * FROM data_sources;"

# Full-text composition search manually
docker compose exec db psql -U meduser -d meddb \
  -c "SELECT name, composition1 FROM medicines WHERE composition_ts @@ plainto_tsquery('Paracetamol') LIMIT 10;"

# Trigram fuzzy name search
docker compose exec db psql -U meduser -d meddb \
  -c "SELECT name, similarity(name, 'Dolo 650') AS sim FROM medicines WHERE similarity(name, 'Dolo 650') > 0.2 ORDER BY sim DESC LIMIT 10;"

# Create a manual backup
docker compose exec db pg_dump -U meduser meddb > backup_$(date +%Y%m%d).sql

# Restore from backup
docker compose exec -T db psql -U meduser meddb < backup_20241201.sql
```

---

## Data ingestion commands

```bash
# Copy the dataset into the data directory
cp /path/to/A_Z_medicines_dataset_of_India.csv data/raw/

# Full ingest with embeddings (~20 min)
docker compose exec api python scripts/ingest.py \
  --csv data/raw/A_Z_medicines_dataset_of_India.csv

# Fast ingest — skip embeddings (2–3 min, composition search works, semantic disabled)
docker compose exec api python scripts/ingest.py \
  --csv data/raw/A_Z_medicines_dataset_of_India.csv \
  --skip-embeddings
```

---

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `POSTGRES_HOST` | `localhost` | PostgreSQL host |
| `POSTGRES_PORT` | `5432` | PostgreSQL port |
| `POSTGRES_DB` | `meddb` | Database name |
| `POSTGRES_USER` | `meduser` | DB username |
| `POSTGRES_PASSWORD` | `medpassword` | **Change in production** |
| `REDIS_HOST` | `localhost` | Redis host |
| `REDIS_PORT` | `6379` | Redis port |
| `REDIS_PASSWORD` | `redispassword` | **Change in production** |
| `REDIS_TTL` | `86400` | Cache TTL in seconds (24h default) |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | Sentence-transformers model name |
| `EMBEDDING_DIM` | `384` | Must match the model above |
| `LOG_LEVEL` | `info` | Python logging level |
| `CORS_ORIGINS` | `*` | Restrict to your domain in production |
| `MAX_RESULTS` | `20` | Cap on results per query |
| `WEIGHT_COMPOSITION` | `0.50` | Score weight for composition match |
| `WEIGHT_SYMPTOM` | `0.30` | Score weight for symptom similarity |
| `WEIGHT_SEMANTIC` | `0.20` | Score weight for semantic name match |

---

## Adding a new data source (future)

The system is built to accept new datasets without schema changes:

1. Write an ingest script in `scripts/` that:
   - Parses your CSV / API response
   - Maps fields to `medicines` columns (at minimum: `name`, `composition1`)
   - Calls `upsert_batch()` to insert
   - Calls `add_name_embeddings()` for new rows
   - Inserts a record in `data_sources`

2. For symptom/indication data, insert into `symptom_vectors`:
   ```sql
   INSERT INTO symptom_vectors (medicine_id, symptom_text, embedding)
   VALUES (%s, %s, %s)
   ```

3. Re-run `REINDEX INDEX idx_name_embedding_ivf` if >50K new rows are added (keeps IVFFlat optimal).

---

## Running tests

```bash
docker compose exec api pytest tests/ -v
```

---

## Production checklist

- [ ] Change all passwords in `.env`
- [ ] Set `CORS_ORIGINS` to your domain
- [ ] Set `LOG_LEVEL=warning`
- [ ] Add SSL termination at Nginx or a load balancer
- [ ] Set up pg_dump cron for backups
- [ ] Increase `uvicorn --workers` based on CPU count (4 × CPU cores)
- [ ] Monitor Redis memory — increase `maxmemory` if hit rate drops
