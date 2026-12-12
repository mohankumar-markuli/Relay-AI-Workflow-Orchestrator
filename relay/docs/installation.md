# Local Installation Guide

## Prerequisites

- **Python 3.11+** (verified on Python 3.12 and 3.14)
- **MongoDB 7+** — choose one of three options:
  1. **MongoDB Atlas Free Tier (M0)** *(easiest, zero local install — see [deployment.md](deployment.md#step-1-set-up-mongodb-atlas-free-m0-cluster))*,
  2. **Docker Desktop** (`docker compose up` starts `mongo:7` automatically), or
  3. **MongoDB Community Server** installed locally on port `27017`.
- **Git**

## Step-by-Step Setup (Windows PowerShell)

```powershell
# 1. Clone the repository
git clone <your-repo-url>
cd Relay-AI-Workflow-Orchestrator

# 2. Create and activate a Python virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies from the relay/ project
pip install --upgrade pip
pip install -r relay/requirements.txt

# 4. Create your local .env file
Copy-Item relay\.env.example relay\.env
```

## Step-by-Step Setup (macOS / Linux)

```bash
git clone <your-repo-url>
cd Relay-AI-Workflow-Orchestrator
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r relay/requirements.txt
cp relay/.env.example relay/.env
```

Next, configure your `.env` using [setup.md](setup.md) and launch the services using [execution.md](execution.md).
