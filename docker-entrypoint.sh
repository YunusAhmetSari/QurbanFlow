#!/bin/sh
# ── QurbanFlow – Startskript im Container ────────────────────────────────────
# Der Container startet als root, damit wir die Rechte der gemounteten Ordner
# (Spender, PDFs, data) anpassen können. Ältere Versionen liefen als root,
# deshalb gehören vorhandene Dateien auf dem Server oft noch root.
# Danach wird der Bot als Benutzer "qurbanflow" (UID 1000) gestartet.
set -e

APP_UID=1000
APP_GID=1000

# Notschalter: RUN_AS_ROOT=true in der .env → Bot läuft wie früher als root
if [ "$(id -u)" = "0" ] && [ "${RUN_AS_ROOT:-false}" = "true" ]; then
    echo "WARNUNG: RUN_AS_ROOT=true – der Bot läuft als root."
    exec "$@"
fi

if [ "$(id -u)" = "0" ]; then
    for dir in /app/Spender /app/PDFs /app/data; do
        mkdir -p "$dir"
        # Nur umstellen, wenn nötig (bei vielen GB Videos spart das Zeit beim Start)
        if [ "$(stat -c %u "$dir")" != "$APP_UID" ] || \
           [ -n "$(find "$dir" ! -user "$APP_UID" -print -quit 2>/dev/null)" ]; then
            echo "Rechte anpassen: $dir → qurbanflow"
            chown -R "$APP_UID:$APP_GID" "$dir"
        fi
    done
    exec setpriv --reuid="$APP_UID" --regid="$APP_GID" --init-groups "$@"
fi

# Schon als normaler Benutzer gestartet (z.B. docker run --user) → direkt starten
exec "$@"
