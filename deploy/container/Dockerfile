# Model-free replay of the cache decisions (calibration check + held-out test split), as a batch job.
# Reads processed/ from S3, writes results/runs/<run-id>/ to S3 (which triggers the summary Lambda).
# Build from the project root on the instance (it already holds models/hf):
#   docker build -f deploy/container/Dockerfile -t semcache-replay .
FROM public.ecr.aws/docker/library/python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY scripts ./scripts
COPY config ./config
COPY docs/calibration ./docs/calibration
COPY docs/dataset ./docs/dataset
COPY deploy/sandbox/decisions.py ./deploy/sandbox/decisions.py
COPY deploy/container/job.py ./job.py
COPY models/hf ./models/hf
ENV PYTHONPATH=/app/src HF_HUB_OFFLINE=1 PYTHONUNBUFFERED=1
RUN useradd --system --create-home app && chown -R app /app
USER app
CMD ["python", "job.py"]
