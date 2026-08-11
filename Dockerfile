# Cloud Run image. Small on purpose: the deterministic plane has no third-party
# dependencies, so the runtime is Python and this package and nothing else.
#
# BASE IMAGE PINNING. The tag below is a moving target -- `python:3.12-slim`
# resolves to a different layer set every security refresh, so an image built
# today and an image built next month are NOT the same artifact. That directly
# contradicts the reproducibility the software itself guarantees: a certificate
# replays bit-for-bit, but the container it ran in does not. Pin by digest for
# any release build. Resolve the current digest once with
#     docker buildx imagetools inspect python:3.12-slim
# and pass it in:
#     docker build --build-arg BASE=python:3.12-slim@sha256:<digest> .
# A real digest is intentionally NOT hard-coded here because it must be one the
# deployer has verified against their own registry, not one copied on faith.
ARG BASE=python:3.12-slim
FROM ${BASE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

# Install the package first so layer caching survives edits to web/ and docs.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

# Static site, served by the same process.
COPY web ./web
COPY examples ./examples
ENV VERITAS_WEB_ROOT=/app/web

# Fail the build rather than the deploy if the image cannot answer.
RUN python -c "from veritas.api.serverless import health; assert health()['ok']"

# Run as an unprivileged user. The default (root) means a process escape owns
# the container; nothing here needs root, so drop it. Created after the build
# steps so pip can still write site-packages, and given ownership of /app only.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin veritas \
    && chown -R veritas:veritas /app
USER 10001

EXPOSE 8080

# Container-native liveness. Cloud Run has its own probes, but a HEALTHCHECK
# makes `docker run` locally, Compose, and any orchestrator that reads it fail
# fast on a wedged process instead of routing traffic to a dead server. Uses the
# stdlib client already present -- no dependency, no shell.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import os,urllib.request,sys; \
sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8080'), timeout=2).status==200 else 1)"

CMD ["python", "-m", "veritas.api.cloudrun"]
