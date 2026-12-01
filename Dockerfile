# QuantPulse India - container image (any VM / cloud / NAS with Docker)
#   docker build -t quantpulse .
#   docker run -d -p 8600:8600 -v quantpulse-data:/app/data \
#     -e BOOTSTRAP_ADMIN_USERNAME=admin -e BOOTSTRAP_ADMIN_PASSWORD='Change-Me-123' quantpulse
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOST=0.0.0.0 \
    PORT=8600 \
    OPEN_BROWSER=false

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --uid 1001 --create-home qp \
    && mkdir -p /app/data /app/logs \
    && chown -R qp:qp /app
USER 1001

EXPOSE 8600
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8600/health', timeout=4)" || exit 1
ENTRYPOINT ["python", "entrypoint.py", "--no-browser"]
