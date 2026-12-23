FROM python:3.12-slim-trixie
WORKDIR /app
ENV PYTHONPATH=/app/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
COPY backend/services/worker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY backend/common.py backend/catalog.json ./backend/
COPY backend/services/worker/main.py ./backend/services/worker/
COPY backend/services/worker/functions/ ./backend/services/worker/functions/
USER 10001:10001
EXPOSE 8080
CMD ["python", "backend/services/worker/main.py"]
