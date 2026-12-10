FROM python:3.12-slim
WORKDIR /code
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY capture_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY capture_service ./capture_service
EXPOSE 50051
CMD ["python", "-m", "capture_service.server"]
