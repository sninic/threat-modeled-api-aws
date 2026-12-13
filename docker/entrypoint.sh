#!/bin/sh
# Container entrypoint: ALB -> task TLS leg (see cloud_design_decisions.md,
# Networking, "Second TLS leg"). Generates a fresh self-signed key pair in
# ephemeral storage at every start, then execs uvicorn on it. The ALB does not
# validate target certificates, so this leg gives confidentiality/integrity,
# not authentication; the private key is never in the image.
set -eu

TLS_DIR="${TLS_DIR:-/tmp/tls}"

umask 077
mkdir -p "$TLS_DIR"
openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout "$TLS_DIR/key.pem" -out "$TLS_DIR/cert.pem" \
  -days 365 -subj "/CN=ai-proxy-task" 2>/dev/null

# ACCESS_LOG decision pending (cloud_todo.md, Layer 5). Default here: keep
# uvicorn's access log; audit events are selected by log_type="audit".
ACCESS_LOG_FLAG="--access-log"
if [ "${UVICORN_ACCESS_LOG:-on}" = "off" ]; then
  ACCESS_LOG_FLAG="--no-access-log"
fi

# exec: uvicorn becomes PID 1 and receives ECS's SIGTERM directly.
exec uvicorn app.main:app \
  --host 0.0.0.0 --port 8000 \
  --ssl-keyfile "$TLS_DIR/key.pem" --ssl-certfile "$TLS_DIR/cert.pem" \
  "$ACCESS_LOG_FLAG"