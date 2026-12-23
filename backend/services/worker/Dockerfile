FROM python:3.12-slim-trixie
WORKDIR /app
ENV PYTHONPATH=/app/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
COPY backend/services/worker/requirements.txt /tmp/requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --timeout 90 --retries 5 --disable-pip-version-check -r /tmp/requirements.txt
COPY backend/common.py backend/catalog.json backend/demo_cases.json ./backend/
COPY backend/services/worker/*.py ./backend/services/worker/
COPY backend/services/worker/functions/ ./backend/services/worker/functions/
USER 10001:10001
EXPOSE 8080
CMD ["python", "backend/services/worker/main.py"]
