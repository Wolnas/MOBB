#!/usr/bin/env bash
# =============================================================================
#  Mob — abre el túnel HTTPS para los webhooks de Zavu
# =============================================================================
#
#  Zavu necesita una URL pública HTTPS para entregar `message.inbound`. En
#  desarrollo se consigue con ngrok.
#
#  REQUISITO (una sola vez): authtoken de una cuenta gratuita de ngrok.
#      https://dashboard.ngrok.com/get-started/your-authtoken
#
#  Uso:
#      ./tunel.sh <authtoken>     # la primera vez, guarda el token y abre
#      ./tunel.sh                 # después, sólo abre
#
#  ⚠️  La URL CAMBIA cada vez que se reinicia ngrok. Hay que actualizarla en
#      el panel de Zavu (Senders > tu sender > Webhook) en cada reinicio.
#
#  ⚠️  Mientras el túnel esté abierto, este puerto está en internet. La API se
#      protege sola: por un Host externo sólo responden /webhook/zavu y /salud
#      (ver `limitar_rutas_publicas` en mob/main.py). Aun así, cerrá el túnel
#      cuando termines de probar.
# =============================================================================
set -euo pipefail

NGROK="${NGROK_BIN:-$(command -v ngrok || echo ./ngrok)}"
PUERTO="${PUERTO:-8000}"

if [ ! -x "$NGROK" ] && ! command -v "$NGROK" >/dev/null 2>&1; then
    echo "ERROR: no se encontró ngrok. Descargalo de https://ngrok.com/download"
    echo "       o indicá su ruta con NGROK_BIN=/ruta/a/ngrok ./tunel.sh"
    exit 1
fi

# --- Guardar el authtoken si se pasó como argumento --------------------------
if [ $# -ge 1 ]; then
    "$NGROK" config add-authtoken "$1"
    echo "Authtoken guardado en ~/.config/ngrok/ngrok.yml"
fi

if [ ! -f "$HOME/.config/ngrok/ngrok.yml" ]; then
    cat <<'AYUDA'
ERROR: ngrok no tiene authtoken configurado.

  1. Creá una cuenta gratuita:  https://dashboard.ngrok.com/signup
  2. Copiá tu token de:         https://dashboard.ngrok.com/get-started/your-authtoken
  3. Volvé a correr:            ./tunel.sh <tu-token>
AYUDA
    exit 1
fi

# --- Comprobar que el backend está arriba ------------------------------------
if ! curl -sf "http://127.0.0.1:${PUERTO}/salud" >/dev/null; then
    echo "ERROR: el backend no responde en :${PUERTO}."
    echo "       Arrancalo con:  uvicorn mob.main:app --reload"
    exit 1
fi

# --- Abrir el túnel ----------------------------------------------------------
echo "Abriendo túnel hacia http://127.0.0.1:${PUERTO} ..."
"$NGROK" http "$PUERTO" --log stdout >/tmp/mob-ngrok.log 2>&1 &
NGROK_PID=$!
trap 'kill $NGROK_PID 2>/dev/null || true' EXIT

# La API local de ngrok (:4040) publica la URL asignada.
for _ in $(seq 1 30); do
    URL=$(curl -s http://127.0.0.1:4040/api/tunnels 2>/dev/null \
        | grep -o 'https://[^"]*' | head -1 || true)
    [ -n "${URL:-}" ] && break
    sleep 1
done

if [ -z "${URL:-}" ]; then
    echo "ERROR: no se pudo obtener la URL. Revisá /tmp/mob-ngrok.log"
    exit 1
fi

cat <<FIN

===============================================================================
  TÚNEL ABIERTO
===============================================================================

  URL del webhook para el panel de Zavu:

      ${URL}/webhook/zavu

  Configuración en Zavu — Senders > tu sender > Webhook:
      • Webhook URL     : ${URL}/webhook/zavu
      • Evento          : message.inbound  (activado)
      • Copiá el secreto y pegalo en mob_mysql/.env:
            ZAVU_WEBHOOK_SECRET=<el-secreto-del-panel>
        Después reiniciá uvicorn para que lo tome.

  Comprobación rápida:
      curl ${URL}/salud

  Por este túnel SÓLO responden /webhook/zavu y /salud. El resto de la API
  (incluido /casos/{id}, que expone carnet y datos clínicos) sigue accesible
  únicamente desde localhost.

  Ctrl-C para cerrar el túnel.
===============================================================================

FIN

wait $NGROK_PID
