#!/bin/sh
# ── QurbanFlow – Startskript im Container ────────────────────────────────────
# Der Container startet als root, damit wir die Rechte der gemounteten Ordner
# (Spender, PDFs, data) anpassen können. Ältere Versionen liefen als root,
# deshalb gehören vorhandene Dateien auf dem Server oft noch root.
# Danach wird der Bot ohne root-Rechte gestartet.
#
# Welche Benutzer-ID? Im lokalen Modus legt der Telegram-API-Server jede
# empfangene Datei in /var/lib/telegram-bot-api ab – in Ordnern, die nur sein
# eigener Benutzer lesen darf (beim aiogram-Image UID 101, Rechte 0750).
# Der Bot muss diese Dateien kopieren können, also übernimmt er dieselbe
# Benutzer-ID. Ohne diesen Ordner (kein lokaler API-Server) läuft er als 1000.
set -e

TG_DIR=/var/lib/telegram-bot-api
APP_UID=1000
APP_GID=1000

# Notschalter: RUN_AS_ROOT=true in der .env → Bot läuft wie früher als root
if [ "$(id -u)" = "0" ] && [ "${RUN_AS_ROOT:-false}" = "true" ]; then
    echo "WARNUNG: RUN_AS_ROOT=true – der Bot läuft als root."
    exec "$@"
fi

if [ "$(id -u)" = "0" ]; then
    if [ -d "$TG_DIR" ]; then
        tg_uid="$(stat -c %u "$TG_DIR")"
        tg_gid="$(stat -c %g "$TG_DIR")"
        if [ "$tg_uid" != "0" ]; then
            APP_UID="$tg_uid"
            APP_GID="$tg_gid"
        fi
    fi
    echo "Bot läuft als Benutzer-ID $APP_UID (Gruppe $APP_GID)"

    for dir in /app/Spender /app/PDFs /app/data; do
        mkdir -p "$dir"
        # Nur umstellen, wenn nötig (bei vielen GB Videos spart das Zeit beim Start)
        if [ "$(stat -c %u "$dir")" != "$APP_UID" ] || \
           [ -n "$(find "$dir" ! -user "$APP_UID" -print -quit 2>/dev/null)" ]; then
            echo "Rechte anpassen: $dir → $APP_UID:$APP_GID"
            chown -R "$APP_UID:$APP_GID" "$dir"
        fi
    done
    export HOME=/tmp
    exec setpriv --reuid="$APP_UID" --regid="$APP_GID" --clear-groups "$@"
fi

# Schon als normaler Benutzer gestartet (z.B. docker run --user) → direkt starten
exec "$@"
