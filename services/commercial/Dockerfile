FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates libgomp1 && rm -rf /var/lib/apt/lists/*
RUN --mount=type=secret,id=ca,target=/etc/ssl/certs/ca-certificates.crt PIP_CERT=/etc/ssl/certs/ca-certificates.crt python -m pip install --no-cache-dir uv
ENV PYTHONPATH=/app/src:/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LITELLM_LOCAL_MODEL_COST_MAP=True UV_NO_CACHE=1
WORKDIR /app
COPY src/merit /app/src/merit
COPY third_party/cosci /app/third_party/cosci
COPY scripts/runners /app/scripts/runners
COPY scripts/commercial.sh /app/scripts/commercial.sh
COPY services/gateway/live/live_store.py /app/services/gateway/live/live_store.py
COPY services/commercial /app/services/commercial
COPY tests/commercial /app/tests/commercial
ARG MERIT_BUILD_COMMIT
ENV MERIT_BUILD_COMMIT=${MERIT_BUILD_COMMIT}
RUN --mount=type=secret,id=ca,target=/etc/ssl/certs/ca-certificates.crt export UV_SYSTEM_CERTS=true && test -n "$MERIT_BUILD_COMMIT" && bash scripts/commercial.sh --test && chmod -R a+rX /app && mkdir /data && chown 10001:10001 /data
USER 10001:10001
EXPOSE 8765
ENTRYPOINT ["/app/.venv/commercial/env/bin/python","-m","services.commercial","--gateway"]
