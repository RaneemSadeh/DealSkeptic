# Run DealSkeptic on Oracle Cloud

> **Status:** these steps are written but have not been run yet. GitHub builds and starts the app container after the tests and the gate pass. The Oracle parts below (server, Vault, Object Storage) are untested.

You get a public HTTPS address on a free Arm server. Only the web page is exposed; the MCP server stays inside the private Docker network.

## 1. Create the server

1. Create an **Ampere (Arm)** VM with Ubuntu 24.04, 2 OCPUs and 12 GB of memory. Free servers must be in your home region.
2. In the subnet's security list, allow inbound TCP **80** and **443** only. Keep SSH (22) limited to your own address.
3. Point a domain or a free dynamic DNS name at the server's public address.

## 2. Install Docker and get the code

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo iptables -I INPUT 6 -p tcp -m multiport --dports 80,443 -j ACCEPT
git clone https://github.com/RaneemSadeh/DealSkeptic.git && cd DealSkeptic
```

## 3. Keys from Vault

Store `ANTHROPIC_API_KEY` and `QDRANT_API_KEY` as secrets in OCI Vault, and allow the server to read them through an instance principal. Then write them into `.env`:

```bash
secret() { oci secrets secret-bundle get --auth instance_principal --secret-id "$1" \
  --query 'data."secret-bundle-content".content' --raw-output | base64 -d; }
umask 077
{
  echo "LLM_PROVIDER=anthropic"
  echo "ANTHROPIC_API_KEY=$(secret "$ANTHROPIC_SECRET_OCID")"
  echo "QDRANT_URL=$QDRANT_URL"
  echo "QDRANT_API_KEY=$(secret "$QDRANT_SECRET_OCID")"
  echo "SITE_ADDRESS=your-name.example.com"
  echo "DAILY_BUDGET_USD=3"
} > .env
```

A free Arm server has no graphics card, so use Claude there rather than a local model.

## 4. Reports from Object Storage

```bash
oci os object bulk-download --auth instance_principal --bucket-name filings --download-dir data/filings
docker compose build
docker compose run --rm mcp dealskeptic ingest
```

## 5. Start it

```bash
docker compose --profile https up -d
```

Open the address on your phone. To check cost and time, read `runs/ledger.jsonl`: every review adds one line with its time, cost, tool calls and skeptic decisions.

**Keep it alive.** Oracle can reclaim a server that stays idle for 7 days. Qdrant Cloud suspends a free cluster after 1 unused week and deletes it after 4. `dealskeptic ingest` rebuilds the database from the reports.
