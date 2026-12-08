# FUTURE / NOT IN USE: client portals currently run local-only (`trust portal serve <slug>` on the analyst's machine).
# Kept for a later hosted deployment; see docs/deploy-portal.md.
# Single-tenant trust portal: ONE container serves ONE client (mount that client's TRUST_HOME at /data).
# The container listens on 0.0.0.0 *inside* its network namespace only; compose publishes it on 127.0.0.1 and
# the only way in from the internet is an outbound Cloudflare Tunnel. No inbound ports are opened on the host.
FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src ./src
COPY catalog ./catalog
COPY templates ./templates
COPY content ./content
COPY deploy ./deploy
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm
# git: the portal commits evidence into the client's git repo. age: encrypted backups (deploy/backup.sh).
RUN apt-get update && apt-get install -y --no-install-recommends git age \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 portal \
    && mkdir -p /data && chown portal:portal /data
COPY --from=build --chown=portal:portal /app /app
ENV PATH="/app/.venv/bin:$PATH" TRUST_HOME=/data PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER portal
WORKDIR /app
# git refuses repos owned by another uid unless told; /data is owned by `portal` in the volume.
RUN git config --global user.name "trust-portal" && git config --global user.email "trust-portal@localhost" \
    && git config --global --add safe.directory '*'
EXPOSE 8800
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8800/login', timeout=4).status == 200 else 1)"
# TRUST_CLIENT = client slug (env). --allow-remote is needed because the bind is 0.0.0.0 inside the container; compose publishes it on 127.0.0.1 only.
CMD ["sh", "-c", "exec trust portal serve \"$TRUST_CLIENT\" --host 0.0.0.0 --port 8800 --allow-remote"]
