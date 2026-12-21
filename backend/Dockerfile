FROM python:3.12-slim
LABEL org.opencontainers.image.version="1.0.0" org.opencontainers.image.title="LIMS 17025 Backend"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app

# Keep the API process unprivileged. The named Compose volume is initialized
# from this directory and inherits its ownership on first mount.
RUN mkdir -p /app/var/lims-attachments \
    && chown -R 10001:10001 /app/var \
    && chmod 0750 /app/var/lims-attachments

USER 10001:10001

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
