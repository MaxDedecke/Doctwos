# Datenbank-Image (O-408): pgvector auf PostgreSQL 16, gehärtet wie die Codena-Images.
# - apt-get upgrade zieht die Debian-Sicherheitskorrekturen (OpenSSL, Kerberos, glibc, zlib), die das
#   Upstream-Image erst mit dem nächsten Release bekommt. PostgreSQL und pgvector bleiben auf dem Stand des
#   Basisimages (hold), damit Server- und Erweiterungsversion nur mit dem Digest wechseln.
# - gosu ist ein Go-Binary mit altem Go-Laufzeitcode (35 Funde ohne Debian-Korrektur). Der Entrypoint nutzt es
#   nur für `gosu postgres <befehl>`; setpriv aus util-linux leistet dasselbe.
FROM pgvector/pgvector:0.8.7-pg16-trixie@sha256:c28c0b700f3f1b5eec14082b31ad6e7c8a566d14386323609c615315e7c0ffc8

RUN apt-mark hold postgresql-16 postgresql-client-16 libpq5 >/dev/null \
    && apt-get update && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /usr/local/bin/gosu \
    && printf '%s\n' '#!/bin/sh' \
        'set -e' \
        'user="$1"; shift' \
        'exec setpriv --reuid="$user" --regid="$user" --init-groups -- "$@"' \
        > /usr/local/bin/gosu \
    && chmod 755 /usr/local/bin/gosu
