FROM python:3.12-slim

RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /project

# CPU-only torch FIRST — prevents sentence-transformers pulling 4GB CUDA
RUN pip install --no-cache-dir \
    torch \
    --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download embedding model into the image
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

COPY . .

# Make entrypoint executable (in case Windows stripped the bit)
RUN chmod +x /project/entrypoint.sh

EXPOSE 8000

# Use shell entrypoint — exports PYTHONPATH=/project at OS level
# so ALL child processes (uvicorn workers) inherit it
ENTRYPOINT ["/bin/sh", "/project/entrypoint.sh"]
