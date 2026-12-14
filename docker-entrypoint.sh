#!/bin/bash
set -e

# 1. Run database migrations
python -m alembic upgrade head

# 2. Start standalone gRPC CaptureService (:50051) in background
python -m app.grpc.server &
GRPC_PID=$!

# Forward shutdown signals cleanly to both processes
cleanup() {
    kill -TERM "$GRPC_PID" 2>/dev/null || true
    wait "$GRPC_PID" 2>/dev/null || true
}
trap cleanup INT TERM

# 3. Start FastAPI AI Server (:8000) in foreground
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 &
API_PID=$!

# Wait for either process to exit; if one dies, stop the container
wait -n "$GRPC_PID" "$API_PID" 2>/dev/null || wait "$API_PID"
STATUS=$?
cleanup
exit "$STATUS"
