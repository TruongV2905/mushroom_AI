FROM python:3.12-slim

WORKDIR /code
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# System libs required by OpenCV & Ultralytics YOLO on Debian slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    libgl1 \
    libxcb1 \
    && rm -rf /var/lib/apt/lists/*

# Install base API + gRPC + MinIO dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install YOLO (Ultralytics + CPU PyTorch wheel by default to keep image compact)
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir --extra-index-url ${TORCH_INDEX_URL} torch torchvision \
    && pip install --no-cache-dir ultralytics

COPY app ./app
COPY proto ./proto
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini
COPY model_weights ./model_weights
COPY docker-entrypoint.sh ./docker-entrypoint.sh

RUN sed -i 's/\r$//' ./docker-entrypoint.sh && chmod +x ./docker-entrypoint.sh

EXPOSE 8000 50051

CMD ["./docker-entrypoint.sh"]
