# pg_dump of the same version as the database, and restic, which encrypts everything before it leaves the server.
FROM postgres:16-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends restic ca-certificates openssh-client \
    && rm -rf /var/lib/apt/lists/*
COPY deploy/backup.sh deploy/restore-inside.sh /usr/local/bin/
ENTRYPOINT ["bash"]
