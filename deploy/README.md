# Despliegue (Modal + MySQL + Telegram)

El bot **no depende de Zavu** en producción. Usa la Bot API de Telegram
(`TELEGRAM_BOT_TOKEN`) y el webhook `POST /webhook/telegram`.

Modal hospeda la API. MySQL va aparte (Railway, Aiven, VPS…).

## 1. MySQL remoto

Creá una instancia MySQL 8 con dos bases: `mob` y `mob_medicos` (o dejá que
`init.sql` / `init_medicos.sql` las creen si el usuario tiene permiso).

En `mob_mysql/.env` (o en el secret de Modal) poné:

```
DB_HOST=...
DB_PORT=3306
DB_USER=...
DB_PASSWORD=...
DB_NAME=mob
DB_NAME_MEDICOS=mob_medicos
```

Aplicá esquema y datos:

```bash
source .venv/bin/activate
PYTHONPATH=. python scripts/aplicar_migraciones_remotas.py --seed
```

## 2. Token del bot

En BotFather, el token de `@Mobb29_bot`. En el `.env` local y en Modal:

```
TELEGRAM_BOT_TOKEN=123456:ABC...
TELEGRAM_WEBHOOK_SECRET=$(openssl rand -hex 24)
MOB_JWT_SECRET=$(openssl rand -hex 32)
MOB_ENTORNO=produccion
```

## 3. Modal

```bash
pip install modal
modal setup                    # o: modal token new
modal secret create mobb-env \
  DB_HOST=... DB_PORT=3306 DB_USER=... DB_PASSWORD=... \
  DB_NAME=mob DB_NAME_MEDICOS=mob_medicos \
  TELEGRAM_BOT_TOKEN=... TELEGRAM_WEBHOOK_SECRET=... \
  MOB_JWT_SECRET=... MOB_ENTORNO=produccion MOB_LOG_LEVEL=INFO

modal deploy deploy/modal_app.py
```

La URL sale al final (`https://….modal.run`).

## 4. Webhook

```bash
PYTHONPATH=. python scripts/configurar_webhook_telegram.py https://….modal.run
```

Probá: abrí https://t.me/Mobb29_bot y mandá `/start` o un teléfono.

## Coste

`min_containers=1` mantiene una réplica tibia (~siempre lista para Telegram).
Si el crédito aprieta, bajalo a `0` en `deploy/modal_app.py` (habrá cold start
de unos segundos en el primer mensaje).
