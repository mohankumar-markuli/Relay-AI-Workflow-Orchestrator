# Free Production Deployment Guide (Live Submission)

This guide walks you step-by-step through hosting **Relay** completely **free of cost** so you can submit a live URL for your capstone evaluation.

## Free Hosting Architecture

| Component | Free Provider | Free Tier Allowance | Purpose |
|---|---|---|---|
| **Database & Queue** | **MongoDB Atlas (M0 Sandbox)** | 512 MB storage, shared RAM, forever free | Durable storage for workflows, runs, traces, approvals, and `queue_jobs` |
| **API + Worker + Mock World** | **Render (Free Web Services)** | 750 free instance hours/month, HTTPS included | Hosts `relay-api` (with `WORKER_EMBEDDED=true`) and `relay-mock-world` |
| **Operator Console UI** | **Streamlit Community Cloud** | Unlimited public apps, HTTPS included | Hosts `relay/src/ui/streamlit_app.py` |
| **LLM Provider** | **OpenRouter** | Free models available (e.g., `:free` variants) or low-cost Gemini Flash | Powers `ai` nodes and the NL compiler |

---

## Step 1: Set Up MongoDB Atlas (Free M0 Cluster)

1. Go to [mongodb.com/cloud/atlas](https://www.mongodb.com/cloud/atlas) and sign up / log in.
2. Click **Create** -> choose **M0 (Free)** -> pick a region close to your Render region (e.g., `Oregon (us-west-2)` or `Singapore`) -> click **Create Deployment**.
3. Create a Database User:
   - Username: `relay_user`
   - Password: click **Autogenerate Secure Password** (avoid `@`, `:`, `/` or URL-encode them) and save it.
   - Role: **Read and write to any database**.
4. Configure **Network Access**:
   - Click **Network Access** in the left sidebar -> **Add IP Address** -> click **Allow Access from Anywhere (`0.0.0.0/0`)** -> **Confirm**.
   *(Required because Render free web services use dynamic outbound IPs.)*
5. Copy your Connection String:
   - Click **Database** -> **Connect** -> **Drivers** -> Python -> copy the URI:
     ```text
     mongodb+srv://relay_user:<YOUR_PASSWORD>@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority
     ```

---

## Step 2: Get Your OpenRouter API Key

1. Go to [openrouter.ai](https://openrouter.ai/) and sign in.
2. Open **Keys** -> **Create Key** -> copy your `sk-or-v1-...` key.
3. Recommended models:
   - Free tier: `google/gemini-2.0-flash-exp:free` or `meta-llama/llama-3.3-70b-instruct:free`
   - Low-cost reliable JSON: `google/gemini-2.0-flash-001`

---

## Step 3: Push Repository to GitHub

Make sure your `.env` is **not** committed (`.gitignore` already excludes it), then push to a public GitHub repository:

```powershell
git add .
git commit -m "Complete Relay AI Workflow Orchestrator (MongoDB + FastAPI + Streamlit)"
git push origin main
```

---

## Step 4: Deploy API & Mock World on Render (Blueprint)

This repository includes a ready-to-use [`render.yaml`](../../render.yaml) at the repo root that defines both `relay-mock-world` and `relay-api`.

1. Go to [dashboard.render.com](https://dashboard.render.com/) and sign in with GitHub.
2. Click **New +** -> **Blueprint** -> select your `Relay-AI-Workflow-Orchestrator` repository.
3. Render automatically reads `render.yaml` and prompts you for the `sync: false` secrets:
   - **`MONGODB_URI`**: Paste your MongoDB Atlas SRV string from Step 1.
   - **`OPENROUTER_API_KEY`**: Paste your OpenRouter key from Step 2.
   - **`MOCK_WORLD_URL`**: Temporarily put `https://relay-mock-world.onrender.com` (you will confirm the exact URL once deployed).
4. Click **Apply** and wait ~3 minutes for both Docker services to build and start.
5. Once live, note:
   - **Mock World URL**: e.g., `https://relay-mock-world.onrender.com`
   - **Relay API URL**: e.g., `https://relay-api.onrender.com`
   - **Auto-generated `RELAY_API_TOKEN`**: Open `relay-api` -> **Environment** -> copy the generated `RELAY_API_TOKEN` (or set your own memorable token).
6. If Render assigned a slightly different URL to `relay-mock-world`, update `MOCK_WORLD_URL` in `relay-api` -> **Environment** and save (auto-redeploys).
7. Verify both services:
   - `https://<your-mock-world>.onrender.com/health` -> `{"status": "ok"}`
   - `https://<your-relay-api>.onrender.com/health` -> `{"status": "ok", ...}`
   - `https://<your-relay-api>.onrender.com/ready` -> `{"database": "ok"}`

> **Note on Render Free Tier Cold Starts:** Free web services spin down after 15 minutes of inactivity and take ~30–50s to wake on the first request. Before your live demo or grading submission, hit `/health` on both URLs to warm them up (or use a free uptime monitor like UptimeRobot pinging `/health` every 14 minutes).

---

## Step 5: Deploy Streamlit Console on Streamlit Community Cloud

1. Go to [share.streamlit.io](https://share.streamlit.io/) and sign in with GitHub.
2. Click **Create app** -> **Yup, I have an app**:
   - **Repository**: `<your-username>/Relay-AI-Workflow-Orchestrator`
   - **Branch**: `main`
   - **Main file path**: `relay/src/ui/streamlit_app.py`
3. Click **Advanced settings...** -> add **Secrets** (TOML format):
   ```toml
   RELAY_API_URL = "https://<your-relay-api>.onrender.com"
   RELAY_API_TOKEN = "<your-relay-api-token>"
   MOCK_WORLD_URL = "https://<your-mock-world>.onrender.com"
   ```
   *(Streamlit Community Cloud automatically exposes top-level keys in `Secrets` as environment variables, which `src/ui/streamlit_app.py` reads via `os.getenv`.)*
4. Click **Deploy!** — Streamlit uses `relay/src/ui/requirements.txt` (minimal dependencies) for a fast ~60s deploy.

---

## Step 6: Verify the Live Deployment Before Submitting

Run the official capstone smoke test from your local machine directly against your live Render URLs:

```powershell
cd relay
python scripts/smoke_test.py `
  --url https://<your-relay-api>.onrender.com `
  --token <your-relay-api-token> `
  --world https://<your-mock-world>.onrender.com
```

### Pre-Submission Checklist
- [ ] `GET /health` and `GET /ready` return `200 OK` on Render.
- [ ] `smoke_test.py` passes **28/28** against the live Render URL.
- [ ] Streamlit console loads all 4 seed workflows, shows run traces, and approves/rejects pending approvals.
- [ ] `wf_support_triage` tested live with `pay_001`, `pay_002`, and `pay_inject_001` using your OpenRouter key.
- [ ] `.env` is NOT in GitHub (`git status` is clean, no secrets committed).
- [ ] GitHub Actions CI (`lint-and-test` + `docker-build`) is green on your latest commit.
