# Build from the repo root:
#   docker build --platform linux/amd64 -t ai-proxy:$(git describe --always --dirty) .
# Explicit COPY paths only, so .env, .venv, infra/, state and plans can't land
# in the image even if .dockerignore is wrong.
# Debian 13 (trixie), pinned by digest.
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# openssl: the entrypoint generates the ALB -> task TLS key pair at start.
# upgrade: picks up Debian security fixes released after the pinned base digest.
RUN apt-get update \
 && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends openssl \
 && rm -rf /var/lib/apt/lists/*

# /tmp is the only writable path under the read-only root (ecs.tf) and holds the
# TLS key pair, so only the app user may write it.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
 && chown 10001:10001 /tmp \
 && chmod 0700 /tmp

WORKDIR /srv
COPY requirements.txt .
# The base image's pip predates fixes for install-time path traversal CVEs;
# upgrade before it installs anything from PyPI.
RUN pip install --upgrade "pip>=26.2" \
 && pip install -r requirements.txt \
 && pip uninstall -y pip

COPY app/ app/
# Pinned RDS trust anchor for verify-full; DB_CA_BUNDLE points here (ecs.tf).
COPY certs/rds-global-bundle.pem /srv/certs/rds-global-bundle.pem
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh

# Fargate creates the /tmp bind mount root-owned 0755 unless the image declares
# the same path as a VOLUME; then it copies this directory, owner and mode included.
# Keep this after the chown above: build changes to a VOLUME path are discarded.
VOLUME ["/tmp"]

USER 10001
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]