"""Allow running the gRPC Capture Service via `python -m app.grpc.server`."""

from __future__ import annotations

import sys

from app.grpc.server.server import serve

if __name__ == "__main__":
    try:
        serve()
    except KeyboardInterrupt:
        sys.exit(0)
