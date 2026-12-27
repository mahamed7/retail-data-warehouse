# The website, the import worker and the watcher: one image, three commands (see compose.yml).
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt ./
COPY web/requirements.txt web/
COPY deploy/requirements.txt deploy/
RUN pip install --no-cache-dir -r deploy/requirements.txt
COPY . .
# The number is fixed, so that files keep their owner in a backup and on another server.
RUN useradd --uid 10001 --create-home dukaan \
    && mkdir -p data/shops data/web/static data/web/status \
    && chown -R dukaan data && chmod 700 data/shops
USER dukaan
WORKDIR /app/web
