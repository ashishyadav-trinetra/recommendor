# MedFind — Commands & Get Started Reference

## Default Passwords

| Service | Username | Password | Port |
|---|---|---|---|
| PostgreSQL | `meduser` | `medpassword` | `5432` |
| Redis | — | `redispassword` | `6379` |
| API | — | — | `8000` |
| Frontend | — | — | `3000` |

> Change all passwords in `.env` before going to production.

---

## Get Started — Kaggle Dataset Only

Fastest setup. Composition-based search works immediately. Symptom search requires running embeddings separately.

```bash
# 1. Start all containers
docker compose up -d --build

# 2. Copy your CSV into the container
docker compose cp data/raw/A_Z_medicines_dataset_of_India.csv api:/project/data/raw/A_Z_medicines_dataset_of_India.csv

# 3. Load medicines — fast (2-3 min, no embeddings)
docker compose exec -e PYTHONPATH=/project api python scripts/ingest.py \
  --csv /project/data/raw/A_Z_medicines_dataset_of_India.csv \
  --skip-embeddings

# 4. (Optional) Generate name embeddings for semantic search — slow (~20 min)
docker compose exec -e PYTHONPATH=/project api python scripts/ingest.py \
  --csv /project/data/raw/A_Z_medicines_dataset_of_India.csv

# Done — test at http://localhost:8000/api/search?q=Dolo%20650&limit=10
```

---

## Get Started — PubMed Only

Requires medicines table to exist first (run Kaggle ingest above), then enriches with clinical evidence.

```bash
# 1. Install requests in the running container (or rebuild with updated requirements.txt)
docker compose exec api pip install requests

# 2. Copy the ingest script
docker compose cp scripts/ingest_pubmed.py api:/project/scripts/ingest_pubmed.py

# 3. Dry run — see what PubMed returns without writing
docker compose exec -e PYTHONPATH=/project api python scripts/ingest_pubmed.py \
  --medicine "Paracetamol" --dry-run

# 4. Run for real on a specific medicine
docker compose exec -e PYTHONPATH=/project api python scripts/ingest_pubmed.py \
  --medicine "Paracetamol"

# 5. Scale up — top 500 medicines, skip already processed
docker compose exec -e PYTHONPATH=/project api python scripts/ingest_pubmed.py \
  --limit 500 --skip-existing

# 6. Flush Redis so new data is searchable immediately
docker compose exec redis redis-cli -a redispassword FLUSHDB
```

---

## Get Started — Both Sources (Recommended)

```bash
# 1. Start containers
docker compose up -d --build

# 2. Load Kaggle data
docker compose cp data/raw/A_Z_medicines_dataset_of_India.csv api:/project/data/raw/A_Z_medicines_dataset_of_India.csv
docker compose exec -e PYTHONPATH=/project api python scripts/ingest.py \
  --csv /project/data/raw/A_Z_medicines_dataset_of_India.csv --skip-embeddings

# 3. Install requests
docker compose exec api pip install requests

# 4. Copy PubMed script
docker compose cp scripts/ingest_pubmed.py api:/project/scripts/ingest_pubmed.py

# 5. Run PubMed enrichment
docker compose exec -e PYTHONPATH=/project api python scripts/ingest_pubmed.py \
  --limit 500 --skip-existing

# 6. Flush cache
docker compose exec redis redis-cli -a redispassword FLUSHDB

# Test — symptom search
# http://localhost:8000/api/search?q=fever+and+pain&limit=10
```

---

## Docker Commands

```bash
# Start everything
docker compose up -d

# Start and rebuild images (after code changes)
docker compose up -d --build

# Force full rebuild (no cached layers)
docker compose build --no-cache
docker compose up -d

# Stop everything (data preserved)
docker compose down

# Stop and wipe ALL data volumes (DESTRUCTIVE)
docker compose down -v

# Check status of all containers
docker compose ps

# Stream logs for all containers
docker compose logs -f

# Stream logs for specific container
docker compose logs -f api
docker compose logs -f db
docker compose logs -f redis
docker compose logs -f frontend

# Restart a single container (picks up file changes)
docker compose restart api
docker compose restart frontend

# Copy a file from host into a container
docker compose cp app/services/cache.py api:/project/app/services/cache.py

# Copy a file from container to host
docker compose cp api:/project/data/raw/somefile.csv data/raw/

# Run a one-off command in a container
docker compose exec api python -c "from app.nlp.embedder import load_model; load_model()"

# Run with extra env vars
docker compose exec -e PYTHONPATH=/project api python scripts/ingest.py --help
```

---

## Database Commands

```bash
# Open PostgreSQL interactive shell
docker compose exec db psql -U meduser -d meddb

# Run a single SQL query
docker compose exec db psql -U meduser -d meddb -c "SELECT COUNT(*) FROM medicines;"

# Check all table row counts
docker compose exec db psql -U meduser -d meddb -c "
  SELECT 'medicines' AS tbl, COUNT(*) FROM medicines
  UNION ALL
  SELECT 'symptom_vectors', COUNT(*) FROM symptom_vectors
  UNION ALL
  SELECT 'medicine_evidence', COUNT(*) FROM medicine_evidence
  UNION ALL
  SELECT 'data_sources', COUNT(*) FROM data_sources;
"

# Check data sources loaded
docker compose exec db psql -U meduser -d meddb -c "SELECT * FROM data_sources;"

# Check medicines with no embedding
docker compose exec db psql -U meduser -d meddb -c \
  "SELECT COUNT(*) FROM medicines WHERE name_embedding IS NULL;"

# Fuzzy name search test
docker compose exec db psql -U meduser -d meddb -c \
  "SELECT name, similarity(name, 'Dolo 650') AS sim
   FROM medicines WHERE similarity(name, 'Dolo 650') > 0.2
   ORDER BY sim DESC LIMIT 10;"

# Composition full-text search test
docker compose exec db psql -U meduser -d meddb -c \
  "SELECT name, composition1 FROM medicines
   WHERE composition_ts @@ plainto_tsquery('Paracetamol') LIMIT 10;"

# List all indexes on medicines table
docker compose exec db psql -U meduser -d meddb -c \
  "SELECT indexname, indexdef FROM pg_indexes WHERE tablename='medicines';"

# Check pgvector extension
docker compose exec db psql -U meduser -d meddb -c \
  "SELECT * FROM pg_extension WHERE extname='vector';"

# Backup the entire database
docker compose exec db pg_dump -U meduser meddb > backup_$(date +%Y%m%d).sql

# Restore from backup
docker compose exec -T db psql -U meduser meddb < backup_20240101.sql

# Connect directly with psql from host (if psql installed)
psql -h localhost -p 5432 -U meduser -d meddb
# Password: medpassword
```

### Inside psql shell

```sql
-- List all tables
\dt

-- Describe a table
\d medicines
\d symptom_vectors

-- Show all indexes
\di

-- Exit
\q

-- Run a query
SELECT name, composition1, price FROM medicines LIMIT 5;

-- Count symptom vectors per medicine
SELECT m.name, COUNT(sv.id) AS vectors
FROM medicines m
LEFT JOIN symptom_vectors sv ON sv.medicine_id = m.id
GROUP BY m.name
ORDER BY vectors DESC
LIMIT 20;
```

---

## Redis Commands

```bash
# Ping Redis (check it's alive)
docker compose exec redis redis-cli -a redispassword PING

# Check memory usage
docker compose exec redis redis-cli -a redispassword INFO memory

# Count all cached recommendation keys
docker compose exec redis redis-cli -a redispassword KEYS "rec:*" | wc -l

# Flush ALL cached results (do this after new data ingestion)
docker compose exec redis redis-cli -a redispassword FLUSHDB

# See TTL of a specific key
docker compose exec redis redis-cli -a redispassword TTL "rec:somekey"

# Get a cached value (for debugging)
docker compose exec redis redis-cli -a redispassword GET "rec:somekey"

# Monitor live commands hitting Redis
docker compose exec redis redis-cli -a redispassword MONITOR

# Check hit/miss stats
docker compose exec redis redis-cli -a redispassword INFO stats | grep keyspace
```

---

## API Endpoints

```bash
# Health check
curl http://localhost:8000/health

# Search by medicine name
curl "http://localhost:8000/api/search?q=Dolo%20650&limit=10"

# Search by salt/ingredient
curl "http://localhost:8000/api/search?q=Paracetamol%20500mg&limit=10"

# Search by symptom
curl "http://localhost:8000/api/search?q=fever+and+pain&limit=10"

# Include discontinued medicines
curl "http://localhost:8000/api/search?q=Dolo%20650&limit=10&include_discontinued=true"

# POST endpoint
curl -X POST http://localhost:8000/api/recommend \
  -H "Content-Type: application/json" \
  -d '{"query": "Dolo 650", "limit": 10}'

# Interactive API docs
open http://localhost:8000/docs
```

---

## Useful One-Liners

```bash
# Check if symptom vectors exist
docker compose exec db psql -U meduser -d meddb -c "SELECT COUNT(*) FROM symptom_vectors;"

# Rebuild IVFFlat index after large data addition
docker compose exec db psql -U meduser -d meddb -c \
  "REINDEX INDEX idx_symptom_embedding_ivf;"

# See most recently ingested medicines
docker compose exec db psql -U meduser -d meddb -c \
  "SELECT name, created_at FROM medicines ORDER BY created_at DESC LIMIT 10;"

# Check cache is working
curl -w "\nTime: %{time_total}s\n" "http://localhost:8000/api/search?q=Dolo%20650&limit=10"
# Run twice — second call should be dramatically faster (cache hit)
```