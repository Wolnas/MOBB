# MOBB — Orientación clínica de cefaleas + evaluación asistida

Mob prioriza la **derivación** de pacientes con cefalea hacia hospitales con
neurocirugía, y da al médico un panel para confirmar citas, registrar la
evaluación y leer estudios con una red neuronal. **No diagnostica.**

| Rama | Contenido |
|---|---|
| `main` | Aplicación completa: API FastAPI, frontend React, MySQL, plantel médico |
| `oncologydata` | Dataset hospitalario (scrapes Firecrawl → CSV de capacidad) |
| `braintumor` | Red ResNet18 de tumores cerebrales (código + pesos) |

Repo: <https://github.com/Wolnas/MOBB>

---

## Qué hace (y qué no)

- ✅ Clasifica riesgo interno (SNNOOP10) para priorizar derivación
- ✅ Agenda citas con doble confirmación (paciente + hospital)
- ✅ Emite un código de asistencia que el médico entrega en persona
- ✅ El médico registra diagnóstico presuntivo, sube el estudio y firma la lectura
- ❌ **No emite diagnósticos** al paciente
- ❌ El paciente **nunca ve** `nivel_riesgo`, banderas ni salida de la red

Fuente clínica: Do TP et al. *Neurology* 2019;92(3):134-144 (SNNOOP10).

---

## Arquitectura

```
Paciente (web / Telegram)
        │
        ▼
   FastAPI (mob/)  ──► MySQL `mob`          (pacientes, casos, citas, estudios)
        │                 MySQL `mob_medicos`  (cuentas del portal médico)
        ▼
   Zavu (Telegram/SMS)     Red ResNet18 (modelo_tumores/)
```

UI dark mode: negro (estructura), morado (IA/datos), blanco (claridad clínica).
Logo y animación en `frontend/public/`.

---

## Arranque rápido (`main`)

### Requisitos

- Python 3.11+
- Node.js 18+
- MySQL 8 en `127.0.0.1:3306`

### 1. Backend

```bash
git clone https://github.com/Wolnas/MOBB.git
cd MOBB
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp mob_mysql/.env.example mob_mysql/.env   # editá DB_USER / DB_PASSWORD
# Crear bases (si no existen) y aplicar migraciones:
mysql -h 127.0.0.1 -u root -p < mob_mysql/init.sql
mysql -h 127.0.0.1 -u root -p < mob_mysql/init_medicos.sql
for f in mob_mysql/migracion_00*.sql; do mysql -h 127.0.0.1 -u root -p < "$f"; done
```

### 2. Dataset hospitalario y médicos demo

```bash
# Opción A: usar el dataset ya embebido en main (datasets/oncology/)
python -m mob_mysql.etl_oncology --resumen
python -m mob_mysql.cargar_hospitales
python -m mob_mysql.cargar_medicos_demo   # clave de todas: demo1234

# Opción B: traer la rama oncologydata y reemplazar datasets/oncology/
git fetch origin oncologydata
git checkout origin/oncologydata -- .
# (o clonar en paralelo y copiar)
```

### 3. Red de tumores (opcional, para el panel médico)

```bash
pip install -r requirements-ia.txt --index-url https://download.pytorch.org/whl/cpu

# Pesos (~43 MB): están en la rama braintumor
git fetch origin braintumor
git checkout origin/braintumor -- models/best_model.pth
mkdir -p modelo_tumores/pesos
mv models/best_model.pth modelo_tumores/pesos/
```

Sin pesos la API arranca igual: la subida de estudios falla de forma controlada
y el médico puede seguir trabajando.

### 4. Levantar

```bash
# Terminal 1 — API
source .venv/bin/activate
uvicorn mob.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — UI
cd frontend && npm install && npm run dev
```

- App: <http://localhost:5173>
- API docs: <http://localhost:8000/docs>
- Salud: `curl http://localhost:8000/salud`

Sin `TELEGRAM_BOT_TOKEN` ni `ZAVU_API_KEY` los mensajes se escriben al log
(modo demo).

### Telegram en producción (Modal)

El bot `@Mobb29_bot` usa la **Bot API oficial** (`/webhook/telegram`), no Zavu.
Guía completa: [`deploy/README.md`](deploy/README.md).

```bash
# 1) MySQL remoto + migraciones
PYTHONPATH=. python scripts/aplicar_migraciones_remotas.py --seed

# 2) Secretos en Modal + deploy
modal setup
modal secret create mobb-env DB_HOST=... TELEGRAM_BOT_TOKEN=... # ver deploy/README.md
modal deploy deploy/modal_app.py

# 3) Registrar webhook
PYTHONPATH=. python scripts/configurar_webhook_telegram.py https://….modal.run
```

---

## Flujo de la demo

1. **Paciente** se registra → cuestionario → elige hospital con neurocirugía
2. Confirma el horario; el **médico** del mismo hospital lo confirma también
3. Al confirmar, el sistema emite un código `MOB-XXXX` (sólo lo ve el médico)
4. El paciente asiste; el médico le entrega el código; el paciente lo carga en Mob
5. El caso entra a la cola del hospital → evaluación → pedido de imagen
6. El médico sube JPG/PNG; la red da prioridad; **él firma la lectura**

Cuentas demo del portal (tras `cargar_medicos_demo`):

| Campo | Valor |
|---|---|
| Email | `*.@mob.demo` (ej. `achavez.f1@mob.demo`) |
| Clave | `demo1234` |
| Código | `NEU-F-01`, `NEU-SJD-01`, … |

---

## Ramas de datasets

### `oncologydata`

Dataset de transparencia hospitalaria (Bolivia). Scrapes de Firecrawl en
`raw/hospitals/`, CSV normalizado en `processed/`, ETL en `etl/`.

```bash
git clone -b oncologydata https://github.com/Wolnas/MOBB.git oncologydata
cd oncologydata
# Integrar en MOB:
#   cp -r . ../MOBB/datasets/oncology/
#   cd ../MOBB && python -m mob_mysql.etl_oncology && python -m mob_mysql.cargar_hospitales
```

### `braintumor`

Clasificador ResNet18 (4 clases: glioma, meningioma, notumor, pituitary),
entrenado sobre resonancia magnética. Incluye `src/` y `models/best_model.pth`.

```bash
git clone -b braintumor https://github.com/Wolnas/MOBB.git braintumor
cd braintumor
# Copiar pesos al proyecto MOB:
#   cp models/best_model.pth ../MOBB/modelo_tumores/pesos/
```

La red es una **señal de prioridad** para el médico, no un diagnóstico. Si la
modalidad no es resonancia, el sistema la marca fuera de dominio.

---

## Smokes y tests

```bash
source .venv/bin/activate
pytest -q
PYTHONPATH=. python scripts/smoke_citas.py
PYTHONPATH=. python scripts/smoke_estudios.py      # necesita pesos + torch
PYTHONPATH=. python scripts/smoke_flujo_completo.py
PYTHONPATH=. python scripts/smoke_plantel.py
```

---

## Estructura de `main`

```
mob/                 API, auth, plantel, IA, notificaciones
mob_mysql/           migraciones, ETL, seeds
frontend/            React (paciente + portal médico)
modelo_tumores/      código de la red (pesos fuera de git en main)
datasets/oncology/   copia operativa del dataset hospitalario
scripts/             smokes y extracción del logo
tests/
```

---

## Variables de entorno

Ver `mob_mysql/.env.example`. Las mínimas:

| Variable | Uso |
|---|---|
| `DB_HOST` / `DB_USER` / `DB_PASSWORD` | MySQL de `mob` |
| `DB_NAME_MEDICOS` | Base del portal (`mob_medicos`) |
| `MOB_JWT_SECRET` | Tokens paciente/médico |
| `ZAVU_API_KEY` | Opcional; sin ella → modo demo |

---

## Licencia y límites

Este sistema orienta la derivación. No reemplaza la evaluación de un
profesional de la salud. El dataset hospitalario y la red de tumores tienen
sus propias licencias/limitaciones; revisá los README de cada rama.
