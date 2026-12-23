FROM python:3.12-slim-trixie
WORKDIR /app
ENV PYTHONPATH=/app/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY backend/services/gateway/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY backend/common.py backend/catalog.json backend/demo_cases.json ./backend/
COPY backend/services/gateway/*.py ./backend/services/gateway/
COPY frontend/ ./frontend/
USER 10001:10001
EXPOSE 8080
CMD ["python", "backend/services/gateway/app.py"]
