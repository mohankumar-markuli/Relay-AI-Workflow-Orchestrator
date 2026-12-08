# Execution & Demo Guide

## 1. Starting the Services (Local)

Open four terminals (with `.venv` activated):

### Terminal 1 — Mock World (External Services + Ledger)
```powershell
python relay-capstone-main/scripts/mock_world.py --port 9210
```

### Terminal 2 — Relay FastAPI Server
```powershell
uvicorn src.api.app:app --host 0.0.0.0 --port 8080
```

### Terminal 3 — Relay Durable Worker
```powershell
python -m src.worker.runner
```

### Terminal 4 — Streamlit Operator Console
```powershell
streamlit run src/ui/streamlit_app.py --server.port 8501
```

Open the console at `http://localhost:8501` and API docs (Swagger) at `http://localhost:8080/docs`.

## 2. Running Automated Tests & Linter

```powershell
ruff check src tests
pytest -v
```

## 3. Running the Capstone Verification Scripts

With Mock World (9210), API (8080), and Worker running:

### Smoke Test
```powershell
python relay-capstone-main/scripts/smoke_test.py --url http://localhost:8080 --token relay-demo-token --world http://localhost:9210
```

### Kill-and-Resume Drill (Exactly-Once Check)
1. Reset the mock world ledger:
   ```powershell
   Invoke-RestMethod -Method Post -Uri http://localhost:9210/admin/reset
   ```
2. Trigger `wf_slow_fulfillment`:
   ```powershell
   Invoke-RestMethod -Method Post -Uri http://localhost:8080/workflows/wf_slow_fulfillment/trigger `
     -Headers @{ Authorization = "Bearer relay-demo-token" } `
     -ContentType "application/json" `
     -Body '{"input": {"order_id": "ord_2003", "customer_email": "lena@example.com"}}'
   ```
3. Watch the Mock World ledger (`http://localhost:9210/admin/ledger`) until the confirmation email appears, then **force-kill** the worker process (`Ctrl+C` / `Stop-Process -Force`) during the 20-second `pack_delay`.
4. Restart the worker (`python -m src.worker.runner`) and wait ~20 seconds for the run to finish.
5. Verify zero duplicates:
   ```powershell
   python relay-capstone-main/scripts/duplication_check.py --url http://localhost:9210
   ```

## 4. Running with Docker Compose

```powershell
cp .env.example .env
docker compose up --build
```

Services exposed:
- Relay API: `http://localhost:8080`
- Streamlit UI: `http://localhost:8501`
- Mock World: `http://localhost:9210`
