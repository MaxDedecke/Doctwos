FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

WORKDIR /app
# Debian-Sicherheitsupdates, die neuer sind als das gepinnte Basisimage (O-400).
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# setuptools/wheel/pip nach der Installation entfernen: zur Laufzeit unnötig, vendored LGPL-3.0 (O-390),
# pip 24.0 mit offenen Schwachstellen (O-400).
RUN pip uninstall -y --no-cache-dir setuptools wheel pip
COPY engines.py app.py ./

# Läuft als root im Container, weil der Docker-Socket des Hosts eingehängt wird. Das Risiko
# begrenzt die schmale API (app.py): feste Images und Argumente, nur das Modellvolume als Mount,
# Zugriff nur mit Token und nur im internen Compose-Netzwerk (kein veröffentlichter Port).
EXPOSE 9000
HEALTHCHECK --interval=30s --timeout=5s --retries=5 CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:9000/health', timeout=3).status == 200 else 1)"
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9000"]
