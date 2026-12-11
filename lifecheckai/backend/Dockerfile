FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WEB_CONCURRENCY=1 AUTO_TRAIN_ON_STARTUP=false
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY lifecheckai/backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY lifecheckai/backend/app ./lifecheckai/backend/app
COPY lifecheckai/backend/data ./lifecheckai/backend/data
COPY lifecheckai/backend/models ./lifecheckai/backend/models
COPY lifecheckai/backend/train_pipeline.py ./lifecheckai/backend/train_pipeline.py
USER 65532:65532
EXPOSE 8000
CMD ["gunicorn", "-k", "uvicorn.workers.UvicornWorker", "-b", "0.0.0.0:8000", "--workers", "1", "lifecheckai.backend.app.main:app"]
