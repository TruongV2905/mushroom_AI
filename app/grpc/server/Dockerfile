FROM python:3.12-slim
WORKDIR /code
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY app/grpc/server/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY app/__init__.py ./app/__init__.py
COPY app/grpc ./app/grpc
EXPOSE 50051
CMD ["python", "-m", "app.grpc.server"]
