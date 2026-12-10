#!/bin/sh
# Ersatz für npm im Laufzeit-Image (O-400): npm selbst ist entfernt, weil seine gebündelten Pakete
# (tar, glob, minimatch) offene Schwachstellen tragen und zur Laufzeit nichts installiert wird.
# Ältere Compose-Dateien starten das Frontend noch mit "npm run start"; nur das wird unterstützt.
if [ "$1" = "run" ] && [ "$2" = "start" ] && [ "$#" -eq 2 ]; then
    exec /app/node_modules/.bin/next start
fi
echo "npm ist in diesem Image nicht enthalten; unterstützt wird nur 'npm run start'." >&2
exit 127
