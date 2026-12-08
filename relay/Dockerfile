FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY relay-capstone-main/data/ ./relay-capstone-main/data/
COPY relay-capstone-main/scripts/ ./relay-capstone-main/scripts/
COPY pyproject.toml .

EXPOSE 8080 8501 9210

CMD ["uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8080"]
