ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FRONTEND_DIR=/app/frontend \
    PORT=8000

WORKDIR /app/backend
COPY backend/requirements.txt backend/requirements-sim.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# WNTR is optional at runtime: scenario results are pre-computed in app/data/.
RUN pip install --no-cache-dir -r requirements-sim.txt \
    || echo "WNTR wheel not available for this platform - using pre-computed WNTR scenarios"

COPY backend/ /app/backend/
COPY frontend/ /app/frontend/
RUN python -m app.network --if-missing

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s \
  CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/api/health')" || exit 1
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
