FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UVICORN_HOST=0.0.0.0 \
    UVICORN_PORT=8000 \
    STUDYSPACE_DB=/data/studyspace.db

WORKDIR /app
RUN groupadd --system studyspace \
    && useradd --system --gid studyspace studyspace \
    && install -d -o studyspace -g studyspace /data

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY src ./src

USER studyspace
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "src.studyspace.api:create_app", "--factory", "--no-access-log"]
