# Execution & Demo Guide

All commands below assume you are inside the `relay/` directory with your virtual environment activated.

## 1. Local Execution (4 Terminals)

Make sure MongoDB is running locally (`mongodb://localhost:27017`) or `MONGODB_URI` in `relay/.env` points to your MongoDB Atlas cluster.

### Terminal 1 — Mock External World (Port 9210)
```powershell
cd relay
python scripts/mock_world.py --port 9210
```

### Terminal 2 — Relay FastAPI Server (Port 8080)
```powershell
cd relay
uvicorn src.api.app:app --host 0.0.0.0 --port 8080
```
- Swagger UI: `http://localhost:8080/docs`
- Liveness: `http://localhost:8080/health`
- Readiness (MongoDB ping): `http://localhost:8080/ready`

### Terminal 3 — Relay Durable Worker
```powershell
cd relay
python -m src.worker.runner
```

### Terminal 4 — Streamlit Operator Console (Port 8501)
```powershell
cd relay
streamlit run src/ui/streamlit_app.py --server.port 8501
```
Open `http://localhost:8501` in your browser.

---

## 2. Docker Compose (One-Command Full Stack)

Starts MongoDB 7, Mock World, API, Worker, and Streamlit Console together:

```powershell
cd relay
Copy-Item .env.example .env
docker compose up --build
```

---

## 3. Automated Tests & Linting

Unit and integration tests use `mongomock://` (in-memory MongoDB) so they run instantly with zero external dependencies:

```powershell
cd relay
ruff check src tests
pytest -v
```

---

## 4. End-to-End Verification Suite

### Option A: One-Command Full E2E Script (Windows PowerShell)
Runs `validate_pack.py`, `smoke_test.py`, `e2e_scenarios.py`, and the live `kill -9` + `duplication_check.py` drill against a running MongoDB:

```powershell
cd relay
powershell -ExecutionPolicy Bypass -File .\tools\run_e2e.ps1 -Python "..\.venv\Scripts\python.exe"
```

### Option B: Run Individual Verification Scripts Manually

1. **Pack Integrity**:
   ```powershell
   python scripts/validate_pack.py
   ```
2. **Official Smoke Test**:
   ```powershell
   python scripts/smoke_test.py --url http://localhost:8080 --token relay-demo-token --world http://localhost:9210
   ```
3. **AI Triage, Prompt Injection & Chaos Drills**:
   ```powershell
   python tools/e2e_scenarios.py --url http://localhost:8080 --token relay-demo-token --world http://localhost:9210
   ```
4. **Kill-and-Resume Drill (`wf_slow_fulfillment`)**:
   ```powershell
   Invoke-RestMethod -Method Post http://localhost:9210/admin/reset
   Invoke-RestMethod -Method Post http://localhost:8080/workflows/wf_slow_fulfillment/trigger `
     -Headers @{ Authorization = "Bearer relay-demo-token" } `
     -ContentType "application/json" `
     -Body '{"input": {"order_id": "ord_2003", "customer_email": "lena@example.com"}}'
   # Wait for confirmation email in http://localhost:9210/admin/ledger,
   # force-kill the worker during the 20s delay, restart the worker, wait for completion, then:
   python scripts/duplication_check.py --url http://localhost:9210
   ```
