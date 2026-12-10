# NexusRAG AWS EC2 `t3.small` Deployment Guide

Production deployment architecture for running NexusRAG's **FastAPI AI backend** and **private Elasticsearch** on a single **AWS EC2 `t3.small`** (**2 vCPU, 2 GiB RAM, Ubuntu 24.04 LTS, ~20 GiB gp3 disk**), while keeping heavy stateful & edge workloads on managed free/serverless tiers.

## Architecture Overview

```mermaid
flowchart LR
    Client["Developer Browser"] --> Vercel["Next.js Web + API (Vercel)"]
    Vercel -->|HTTPS + INTERNAL_API_KEY| Caddy["Caddy TLS Proxy :80/:443 (EC2)"]
    Caddy -->|Private Docker Network| Backend["FastAPI Backend :8000 (EC2, 384m cap)"]
    Backend -->|Internal HTTP :9200| ES["Elasticsearch 8.15 (EC2, 1024m cap / 512m heap)"]
    Backend -->|HTTPS :6333 + API Key| Qdrant["Qdrant Cloud Free"]
    Backend -->|Bolt TLS :7687| Neo4j["Neo4j AuraDB Free"]
    Vercel -->|RESP + Auth :6379| Redis["Redis 7 Alpine (EC2, 96m cap / 64m maxmemory)"]
    Backend -->|Internal TCP :6379| Redis
    Backend -->|HTTPS| R2["Cloudflare R2 / S3 Snapshots"]
```

### 2 GiB RAM Budget on `t3.small`

| Component | Container `mem_limit` | Notes |
| --- | --- | --- |
| Ubuntu 24.04 + Docker Engine | — | ~280–350 MiB host footprint |
| `elasticsearch` (`8.15.3`) | `1024m` | `ES_JAVA_OPTS=-Xms512m -Xmx512m`, single-node, ML & security disabled |
| `backend` (FastAPI / Uvicorn) | `384m` | 1 Uvicorn worker, `--limit-concurrency 16`, `MALLOC_ARENA_MAX=2` |
| `ai-worker` (Python BullMQ) | `320m` | Incremental Tree-sitter + embedding consumer |
| `worker` (Node BullMQ) | `192m` | `NODE_OPTIONS=--max-old-space-size=128` archive downloader |
| `redis` (`7-alpine`) | `96m` | `--maxmemory 64mb`, `volatile-lru`, `--save ""`, AOF + auth required |
| `caddy` (`2-alpine`) | `64m` | Reverse proxy + automatic TLS; zero Elasticsearch exposure |
| **Total container ceiling** | **2,080 MiB** | Active RSS stays ~715 MiB; 2 GiB swap protects against ingestion spikes |

---

## 1. Provision AWS EC2 (`t3.small`)

1. Launch an EC2 instance:
   - **AMI**: Ubuntu Server 24.04 LTS (64-bit x86)
   - **Instance type**: `t3.small` (2 vCPU, 2 GiB RAM)
   - **Storage**: `20 GiB` `gp3` root volume
2. Configure **Security Group** inbound rules:
   - `SSH (22)` → Your IP only (or GitHub runner IPs)
   - `HTTP (80)` → `0.0.0.0/0` (ACME challenge & redirect)
   - `HTTPS (443)` → `0.0.0.0/0` (Caddy TLS endpoint for Vercel)
   - `Custom TCP (6379)` → `0.0.0.0/0` (Password-protected Redis for Vercel serverless functions)
   - **Do NOT open ports `9200`, `9300`, `8000`, `6333`, or `7687`.** Elasticsearch runs strictly inside the `nexusrag_internal` Docker bridge network.

### Add 2 GiB Swap & Kernel Virtual Memory Tuning (Required for Elasticsearch)

SSH into EC2 and run:

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Elasticsearch mmap limit + low swappiness to protect latency
sudo tee /etc/sysctl.d/99-nexusrag.conf >/dev/null <<'EOF'
vm.max_map_count=262144
vm.swappiness=10
EOF
sudo sysctl --system
```

---

## 2. Install Docker & Docker Compose Plugin (Ubuntu 24.04)

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg

sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
  sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list >/dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
newgrp docker

docker --version
docker compose version
```

---

## 3. Configure External Managed Services

### Qdrant Cloud Free

1. Create a Free Tier cluster at [cloud.qdrant.io](https://cloud.qdrant.io/).
2. Copy the cluster endpoint URL (port `6333`) and generate an API key.
3. Set in `/opt/nexusrag/.env`:
   ```env
   QDRANT_URL=https://<cluster-id>.<region>.aws.cloud.qdrant.io:6333
   QDRANT_API_KEY=<qdrant-api-key>
   QDRANT_COLLECTION=code_chunks
   ```

### Neo4j AuraDB Free

1. Create an **AuraDB Free** instance at [console.neo4j.io](https://console.neo4j.io/).
2. Download the generated credentials file and note the `neo4j+s://` Bolt URI.
3. Set in `/opt/nexusrag/.env`:
   ```env
   NEO4J_URI=neo4j+s://<db-id>.databases.neo4j.io
   NEO4J_USERNAME=neo4j
   NEO4J_PASSWORD=<neo4j-password>
   ```

### Elasticsearch (On EC2 Private Network)

Elasticsearch is pre-configured in [docker-compose.yml](./docker-compose.yml):
- `discovery.type=single-node`
- `ES_JAVA_OPTS=-Xms512m -Xmx512m -XX:+ExitOnOutOfMemoryError`
- `xpack.security.enabled=false`, `xpack.ml.enabled=false`, `xpack.monitoring.collection.enabled=false`
- `mem_limit: 1024m`, persistent volume `es_data`
- Internal DNS only: `ELASTICSEARCH_URL=http://elasticsearch:9200` (no `ports:` binding on the host).

### Vercel Frontend Connection

In your Vercel project settings, point the Next.js app to your Caddy HTTPS endpoint and matching shared key:
- `AI_SERVICE_URL=https://api.yourdomain.com`
- `INTERNAL_API_KEY=<same-secret-as-ec2>`

---

## 4. Environment Variables & Initial EC2 Deployment

Create `/opt/nexusrag` on EC2 and copy the deployment files:

```bash
sudo mkdir -p /opt/nexusrag
sudo chown -R "$USER:$USER" /opt/nexusrag
cd /opt/nexusrag
```

Copy `deploy/ec2/docker-compose.yml`, `deploy/ec2/Caddyfile`, and `deploy/ec2/.env.ec2.example` -> `.env`, then populate secrets:

```bash
cp .env.ec2.example .env
chmod 600 .env
nano .env
```

Point a DNS `A` record (e.g. `api.yourdomain.com`) to your EC2 public IP and set `API_DOMAIN=api.yourdomain.com` in `.env` so Caddy automatically issues HTTPS certificates.

Start the stack:

```bash
docker compose pull
docker compose up -d
```

Verify health & memory usage:

```bash
docker compose ps
curl -fsS http://127.0.0.1/health
curl -fsS http://127.0.0.1/ready
docker stats --no-stream
```

Watch logs:

```bash
docker compose logs -f --tail=100 backend elasticsearch caddy
```

> **Note on Background Ingestion Worker**: If you trigger background repository ingestion jobs directly via Redis/BullMQ on the same `t3.small`, run ingestion via a dedicated worker or run one-off jobs carefully so total active memory stays within the 2 GiB + 2 GiB swap envelope. The streaming pipeline (`iter_archive_files` + `index_repository` with `EMBEDDING_BATCH_SIZE=32`) processes files incrementally and bounds Tree-sitter caches to keep spikes small.

---

## 5. GitHub Actions CI/CD Secrets

Workflow file: [deploy-ec2.yml](../../.github/workflows/deploy-ec2.yml)

Push to `main` (touching `apps/ai-service/**` or `deploy/ec2/**`) executes:
`ruff check` + `pytest` + `docker compose config` → build & push `apps/ai-service/Dockerfile` to GHCR → SSH to EC2 → `docker compose pull backend` → `docker compose up -d` → wait for `/health`.

Configure these repository secrets in **GitHub → Settings → Secrets and variables → Actions**:

| Secret | Required | Description |
| --- | --- | --- |
| `EC2_HOST` | Yes | EC2 public IP or DNS name |
| `EC2_USER` | No (default `ubuntu`) | SSH username on EC2 |
| `EC2_SSH_KEY` | Yes | Private SSH key matching `~/.ssh/authorized_keys` on EC2 |
| `EC2_SSH_PORT` | No (default `22`) | Custom SSH port if changed |
| `EC2_DEPLOY_DIR` | No (default `/opt/nexusrag`) | Remote directory containing `.env` |
| `GHCR_READ_TOKEN` | Only if package is private | Classic PAT with `read:packages` scope |
| `GHCR_USERNAME` | Only if package is private | GitHub username owning `GHCR_READ_TOKEN` |

---

## 6. Rollback Procedure

Every CI/CD deploy pins an immutable image tag (`ghcr.io/<owner>/nexusrag-ai-service:sha-<7char>`) inside `/opt/nexusrag/.env`.

To roll back immediately on EC2:

```bash
cd /opt/nexusrag

# 1. Inspect available previous image tags pulled on the instance or in GHCR
docker images 'ghcr.io/*/nexusrag-ai-service'

# 2. Update BACKEND_IMAGE in .env to the last known good SHA tag
sed -i 's|^BACKEND_IMAGE=.*|BACKEND_IMAGE=ghcr.io/<owner>/nexusrag-ai-service:sha-<previous_sha>|' .env

# 3. Pull (if evicted) and restart only the backend container without touching es_data
docker compose pull backend
docker compose up -d --no-deps backend

# 4. Verify health
curl -fsS http://127.0.0.1/health
docker compose logs --tail=50 backend
```

If an automated deploy failed midway, `docker compose up -d --no-deps backend` with the prior `sha-<previous_sha>` restores service within seconds without recreating Elasticsearch or `es_data`.
