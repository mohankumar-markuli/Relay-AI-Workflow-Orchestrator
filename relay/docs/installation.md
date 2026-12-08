# Installation Guide

## Prerequisites

- **Python**: 3.11 or higher (tested on Python 3.12 and 3.14)
- **pip**: 23.0+
- **Git**: For cloning the repository
- **Docker & Docker Compose** *(optional)*: For containerized execution
- **OpenRouter API Key** *(optional for offline tests, required for live LLM `ai` nodes and NL compilation)*

## Local Installation

1. **Clone the repository**:
   ```powershell
   git clone <your-repo-url>
   cd Relay-AI-Workflow-Orchestrator
   ```

2. **Create a virtual environment**:
   ```powershell
   python -m venv .venv
   ```

3. **Activate the virtual environment**:
   - Windows (PowerShell):
     ```powershell
     .\.venv\Scripts\Activate.ps1
     ```
   - macOS / Linux:
     ```bash
     source .venv/bin/activate
     ```

4. **Install dependencies**:
   ```powershell
   pip install --upgrade pip
   pip install -r requirements.txt
   ```
