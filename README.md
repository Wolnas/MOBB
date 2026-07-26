# Mob — backend de triage de cefaleas

API FastAPI que recibe el relato de un paciente en texto libre, extrae las
banderas rojas del mnemónico **SNNOOP10**, clasifica el caso para priorizar la
derivación y notifica al paciente por **Zavu** (Telegram / SMS).

> **Qué hace y qué no hace**
> - ✅ Clasifica riesgo para **priorizar derivación**: ayudar a decidir dónde y
>   cuándo consultar.
> - ❌ **NO emite diagnósticos.** Ninguna salida de esta API es una conclusión
>   médica.
> - ❌ El paciente **nunca ve la terminología de clasificación de riesgo**.
>   `nivel_riesgo` queda en la base de datos, para el equipo médico y el
>   dashboard; el paciente recibe una recomendación de acción.

**Fuente clínica:** Do TP, Remmers A, Schytz HW, et al. *"Red and orange flags
for secondary headaches in clinical practice: SNNOOP10 list."* Neurology.
2019;92(3):134-144. doi:10.1212/WNL.0000000000006697

---

## Arranque en 5 pasos

```bash
# 1. Configurar el entorno (MySQL local ya corriendo con la base `mob`)
cp mob_mysql/.env.example mob_mysql/.env     # editá las credenciales

# 2. Aplicar la migración del registro (idempotente)
mysql -h 127.0.0.1 -u root -p mob < mob_mysql/migracion_001_registro.sql

# 3. Backend
pip install -r requirements.txt
uvicorn mob.main:app --reload                # http://localhost:8000

# 4. Frontend (en otra terminal)
cd frontend && npm install && npm run dev    # http://localhost:5173
```

Documentación interactiva de la API en <http://localhost:8000/docs>.
Chequeo rápido: `curl http://localhost:8000/salud`.

Sin `ZAVU_API_KEY` la app arranca igual, en **modo demo**: compone los mensajes
y los escribe al log en vez de enviarlos.

Si preferís MySQL en contenedor en vez del local, está
`docker compose -f mob_mysql/docker-compose.yml up -d`.

---

## Frontend (React + Vite)

`frontend/` contiene la interfaz **del paciente**: registro → cuestionario →
orientación.

| Paso | Componente | Qué hace |
|---|---|---|
| 1 | `FormularioRegistro.jsx` | Nombre, apellido, carnet, edad y **teléfono** (todos obligatorios). El botón no avanza si el teléfono es inválido. `departamento` es opcional. |
| 2 | `Cuestionario.jsx` | Relato en texto libre, y luego las repreguntas SNNOOP10 con botones Sí / No / No sé. |
| 3 | `Resultado.jsx` | Muestra **sólo** `mensaje_enviado`, el texto compuesto por el backend. |

**Regla que el frontend también respeta:** ninguna pantalla muestra
`nivel_riesgo`, `n_red_flags` ni las banderas, aunque la API los devuelva. El
diseño tampoco reintroduce la alarma por la vía visual: no hay rojos de
urgencia ni íconos de advertencia, porque sería incoherente quitar la palabra
del texto y devolverla con el color.

En desarrollo, Vite hace de proxy de `/api` hacia `:8000` (ver
`frontend/vite.config.js`), así que no hay que configurar CORS a mano. La API
igual declara los orígenes permitidos en `mob/main.py`.

---

## Endpoints

| Método | Ruta | Para qué |
|---|---|---|
| `POST` | `/registro` | Registra un paciente y devuelve su `id` |
| `POST` | `/triage` | Procesa síntomas, clasifica y notifica |
| `GET` | `/casos/{paciente_id}` | Historial de casos (debug y demo) |
| `GET` | `/salud` | Estado de la API y de la base |

### `POST /registro`

```bash
curl -X POST localhost:8000/registro -H 'Content-Type: application/json' -d '{
  "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
  "edad": 34, "telefono": "71234567"
}'
```

Obligatorios: **nombre, apellido, carnet, edad y teléfono**. `departamento`
sigue siendo opcional (sin él no se pueden filtrar hospitales de la zona).

El teléfono se valida como boliviano (+591 y 8 dígitos, u 8 dígitos solos) y se
normaliza a `+59171234567`. Es **la clave de asociación entre el formulario web
y Telegram** — ver la sección correspondiente más abajo. Repetirlo devuelve
`409`, igual que el carnet.

El carnet es la clave con la que se asocia al paciente (columna `UNIQUE`):
repetirlo devuelve `409`. Se normaliza a mayúsculas con espacios colapsados, y
la validación es deliberadamente permisiva (4-15 alfanuméricos) porque el CI
boliviano tiene muchas formas válidas y rechazar una legítima dejaría a alguien
sin poder registrarse.

⚠️  El carnet es un **dato personal sensible**: no se loguea, no se guarda en
el navegador y no aparece en los datos sintéticos de `dataset_a`.

### `POST /triage`

```bash
curl -X POST localhost:8000/triage -H 'Content-Type: application/json' -d '{
  "paciente_id": 1,
  "texto_sintomas": "me empezó de golpe el peor dolor de mi vida y veo borroso"
}'
```

Flujo:

1. `intake_paciente.procesar_mensaje()` extrae los diez campos SNNOOP10.
2. Si falta información → responde con `pregunta`, guarda el caso como
   `parcial` y **no** calcula `nivel_riesgo`. Para continuar, se reenvía la
   respuesta con el `caso_id` devuelto.
3. Si no falta nada → `intake_paciente.finalizar_triage()` cierra el caso con
   `dataset_a.clasificar_riesgo()`.
4. Si el nivel es `urgente` o `seguimiento` → notifica por Zavu.

El cuestionario **corta anticipadamente** si las banderas ya confirmadas
alcanzan el nivel máximo: las banderas sólo suman, así que seguir preguntando
no cambiaría la recomendación y sólo demoraría el aviso.

Errores: paciente o caso inexistente → `404`; texto vacío o muy corto → `422`.

---

## El mensaje que recibe el paciente

Ésta es la regla central del proyecto, y se hace cumplir **por código**:
`mob/notificaciones.py` verifica el texto ya compuesto contra una lista de
términos vedados (`urgente`, `riesgo`, `clasificado`, `grave`, `triage`…). Si
alguien edita una plantilla y filtra terminología de clasificación, el test
falla antes de que el mensaje salga.

Ejemplo real generado por el sistema (caso de máxima prioridad, sin datos
hospitalarios todavía):

```
Hola Ana. Gracias por contarnos lo que estás sintiendo.

Según la información que compartiste, te recomendamos agendar una evaluación
médica a la brevedad.

Estamos completando la información de disponibilidad en hospitales de tu zona;
te contactaremos apenas esté lista.

Si en cualquier momento aparece alguno de estos signos, acudí directamente a un
servicio de emergencias, sin esperar el turno:
• dolor de cabeza que llega a su punto más fuerte en menos de un minuto
• debilidad o adormecimiento de un lado del cuerpo
• dificultad para hablar o para entender
• cambios en la visión o pérdida de visión
• fiebre con rigidez en el cuello
• confusión, convulsiones o pérdida de conocimiento

Este mensaje es una orientación para ayudarte a decidir dónde y cuándo
consultar. No es un diagnóstico ni reemplaza la evaluación de un profesional de
la salud.
```

**Por qué el nivel más alto igual comunica plazo.** Quitar la palabra "urgente"
no puede significar quitar la señal de urgencia: alguien con cefalea en trueno
o papiledema que lea el mensaje como "pedí turno cuando puedas" podría demorar
la consulta de una hemorragia subaracnoidea. Por eso ese nivel da un plazo
concreto ("a la brevedad") y agrega la red de seguridad de arriba. Es lenguaje
calmo y accionable, no alarmista.

---

## El teléfono es la clave de asociación entre canales

**El teléfono es OBLIGATORIO en los dos canales** — formulario web y Telegram —
y es lo que identifica a una persona en todo el sistema.

`pacientes.telefono` es `NOT NULL UNIQUE` y se normaliza siempre a
`+591XXXXXXXX`, de modo que "71234567", "+591 7 123 4567" y "7-123-4567" son la
misma persona y no tres registros distintos.

### Por qué no alcanza con el chat_id

Telegram, a diferencia de WhatsApp, **no expone el número del remitente**: sólo
entrega un `chat_id`. Ese identificador dice *a dónde responder*, no *quién es*:
es propio de una cuenta y un dispositivo, y la misma persona puede escribir
desde otro Telegram, o desde WhatsApp. Por eso el número se pide explícitamente
como un paso más de la conversación, y el `chat_id` vive en
`conversaciones.canal_id`, separado de la identidad del paciente.

### Orden del registro por Telegram

El teléfono se pregunta **primero**, antes que nombre, apellido, carnet y edad:

```
esperando_telefono
   │ el número YA existe en `pacientes` ────────────┐
   │ el número es nuevo                             │
   ▼                                                │
esperando_nombre → esperando_apellido               │
   → esperando_carnet → esperando_edad              │
   → (se crea el paciente)                          │
   ▼                                                ▼
esperando_sintomas → en_preguntas → finalizada
```

Si el número ya está registrado —por ejemplo, porque la persona usó el
formulario web— la conversación se asocia a ese `paciente_id` **sin crear un
duplicado y sin volver a pedir nombre, apellido, carnet ni edad**: se va directo
a las preguntas de síntomas.

Preguntar el teléfono al final haría inútil ese salto: los otros cuatro datos ya
se habrían pedido, y además habría que decidir qué hacer si contradicen a los ya
guardados.

Cada paso valida su entrada y, si es inválida, **repregunta sin avanzar de
estado**. Escribir *nueva* reinicia la conversación.

### Tabla `conversaciones`

| Columna | Para qué |
|---|---|
| `canal` | `telegram`, `whatsapp` u `otro` |
| `canal_id` | El `chat_id`. **A dónde responder, no quién es.** |
| `paciente_id` | NULL hasta que el teléfono resuelve a un paciente |
| `caso_id` | Caso de triage en curso |
| `estado` | Paso de la máquina de estados |
| `datos_parciales` | JSON con lo capturado hasta poder crear el paciente |

Hay un índice único sobre `(canal, canal_id)`: un chat, una conversación.

### Un solo motor de triage

El cuestionario por Telegram **no reimplementa nada**: `mob/conversacion.py`
delega en `ejecutar_triage`, el mismo que usa el formulario web. Duplicar la
lógica clínica sería la forma más rápida de que los dos canales empiecen a
clasificar distinto.

---

## Conectar el dataset hospitalario (Firecrawl)

El dataset vive en `datasets/oncology/` (copia de ONCOLOGY-DATA). Los CSV de
`processed/` y `datasets/` llegaron vacíos: **el contenido real son los scrapes
de Firecrawl** en `raw/hospitals/*.json`, con la forma
`{"markdown": ..., "metadata": {...}}`.

```bash
python -m mob_mysql.etl_oncology --resumen   # scrapes JSON → processed/hospital_capacity.csv
python -m mob_mysql.cargar_hospitales        # CSV → capacidad_hospitalaria (idempotente)
python -m mob_mysql.cargar_medicos_demo      # médicos demo por hospital con neurocirugía
```

`etl_oncology` extrae **sólo lo que la página dice**: nombre, ciudad,
dirección, teléfono (prioriza enlaces `tel:`), email, horarios publicados y
servicios detectados por palabra clave. Si la fuente no lo dice, el campo queda
vacío. De 50 archivos crudos salen 14 hospitales únicos (varios apuntan al
mismo sitio; se deduplica por dominio y se conserva la versión más completa).

Dos columnas separan lo verificado de lo asumido:

- `neurocirugia`: el hospital aparece como opción de derivación.
- `neurocirugia_verificada`: la web lo afirma explícitamente. Hoy son tres
  (Caja Nacional de Salud, Clínica Incor y los que mencionan el servicio en
  texto). El resto son centros de tercer nivel marcados en
  `NEUROCIRUGIA_PARA_DEMO` para que la demo tenga opciones — la UI los muestra
  con la etiqueta "Por confirmar" y **no son dato clínico validado**.

`tiempo_espera_estimado` sale del horario de consulta externa cuando el
hospital lo publica, y dice "No publicado por la fuente" cuando no. Ese mismo
horario define la franja en la que el sistema agenda citas.

No hay que tocar `notificar_paciente`: basta con que
`mob/repositorio_hospitales.py` devuelva filas. La función acepta
indistintamente filas del ORM, diccionarios u objetos `OpcionHospital`:

```python
opciones = (
    sesion.query(CapacidadHospitalaria)
    .filter_by(departamento=paciente.departamento)
    .all()
)
notificar_paciente(paciente, caso, opciones_hospital=opciones)
```

Cada opción se lista **en el orden recibido, sin rankear**: ordenar por tiempo
de espera sería presentar la primera como "la mejor", y el sistema no
recomienda una opción sobre otra. Presenta lo que hay —con su fuente citada— y
deja el análisis al paciente o a quien lo asista, que conoce restricciones que
el sistema no ve (costo, transporte, seguro, familia).

---

## Médicos de demostración

`python -m mob_mysql.cargar_medicos_demo` crea, para cada hospital con
neurocirugía, dos profesionales ficticios y deterministas (volver a correrlo no
duplica nada):

- `mob.medicos_demo`: código tipo `NEU-SJD-01`, que es lo que el paciente
  declara al confirmar la visita y lo que compara el orquestador. También es la
  agenda que usa el sistema de citas.
- `mob_medicos.medicos`: cuenta real del portal para entrar y confirmar la cita
  del lado del hospital. Email tipo `vjustiniano.sjd1@mob.demo`, clave
  `demo1234` para todas.

Los nombres son inventados y sólo sirven para la demo. Si cambia el dataset, el
script borra las cuentas `@mob.demo` que quedaron huérfanas.

### El hospital del médico es obligatorio

El portal es exclusivo de neurocirugía, así que la especialidad no se pregunta:
se fija en `Neurocirugía`. Lo que sí se pide, y es obligatorio, es el hospital,
**elegido de la lista** (`GET /hospitales/neurocirugia`) y no escrito a mano.

Ese nombre es la llave de todo el circuito: la cita guarda
`citas.hospital_nombre` y el médico sólo ve y confirma las citas que coinciden
con `medicos.hospital`. Con texto libre, un `Hospital Frances` contra un
`Hospital Francés` dejaba al médico sin ver ninguna cita, y un médico sin
hospital veía y podía confirmar las de todos los hospitales.

```bash
mysql -h 127.0.0.1 -u root -p < mob_mysql/migracion_007_hospital_obligatorio.sql
```

La migración exige resolver antes las cuentas sin hospital: el `ALTER` falla si
quedan filas en `NULL`.

---

## UI (dark mode)

Paleta tomada del logo del video de marca:

- **Negro** (`#0e1016`): estructura de la app
- **Morado** (`#7854D8` / `#C078F0`): IA y acción principal
- **Blanco**: texto y datos clínicos

Assets en `frontend/public/` (`logo-mob-alfa.png`, `marca-mob.mp4`). Para regenerarlos desde el video fuente:

```bash
PYTHONPATH=. python scripts/extraer_logo.py
```

---

## De la cita a la lectura: el código de asistencia

El tramo entre "el hospital confirma" y "el caso llega al médico" lo sostiene un
código de un solo uso:

1. El paciente elige hospital y confirma el horario.
2. El médico confirma desde su panel. Ahí el sistema **emite el código**
   (`MOB-XXXX`) y lo muestra en su agenda. Al paciente le llega un aviso de que
   la cita quedó en firme, **sin el código**.
3. El paciente asiste. El equipo del hospital le entrega el código en persona.
4. El paciente lo carga en Mob y recién entonces el caso entra a la cola del
   médico, con el nivel interno del triage que el paciente nunca ve.
5. El médico registra su diagnóstico presuntivo y deriva a imagen
   (`evaluaciones`). Sube el estudio, la red da su señal de prioridad y el
   médico firma la lectura que vale.

```bash
mysql -h 127.0.0.1 -u root -p mob < mob_mysql/migracion_008_codigo_y_evaluacion.sql
PYTHONPATH=. python scripts/smoke_flujo_completo.py
```

Por qué un código emitido y no el código público del doctor: el anterior
(`NEU-SJD-01`) está a la vista en el listado de hospitales, así que cualquiera
podía declarar una visita que no ocurrió, y un error de tipeo rechazaba a quien
sí había ido. El código de la cita sólo lo tiene quien estuvo ahí.

Por eso `serializar_cita()` lo oculta por defecto y sólo lo incluye con
`incluir_codigo=True`, que se usa exclusivamente en respuestas al portal médico.
El aviso por Zavu tampoco lo lleva.

### El plantel de cada hospital se arma solo

La agenda que ve el paciente sale de `mob/plantel.py`, que la construye con las
cuentas reales de `mob_medicos.medicos`. Cada médico recibe su código
(`NEU-SJD-01`) al registrarse, y con eso entra al plantel de su hospital sin
que haya que cargar nada a mano.

```bash
mysql -h 127.0.0.1 -u root -p < mob_mysql/migracion_009_codigo_medico.sql
python -m mob_mysql.cargar_medicos_demo     # completa el código de las cuentas ya creadas
PYTHONPATH=. python scripts/smoke_plantel.py
```

Antes la agenda salía de `medicos_demo` y tomaba siempre `.first()`: un médico
que se registraba quedaba invisible para el paciente y todas las citas del
hospital se apilaban sobre el mismo profesional. Ahora `elegir_profesional()`
devuelve **el que menos citas activas tiene**, así que los turnos se reparten
solos a medida que el hospital suma gente.

`medicos_demo` queda como respaldo: se usa únicamente en hospitales del dataset
que todavía no tienen ninguna cuenta en el portal, y sus códigos se siguen
aceptando al validar la asistencia para no romper las citas viejas.

### Cada médico ve sólo su hospital

`medicos.hospital` acota todo lo que el portal muestra: citas por confirmar,
agenda, casos en espera, estudios e imágenes. El acceso a un paciente exige un
vínculo asistencial con ese hospital —una cita vigente o una visita validada—,
verificado en `_verificar_paciente_del_hospital()`.

---

## Red de tumores cerebrales (lectura asistida)

El médico sube el estudio desde su panel y la red le devuelve una **señal de
prioridad**, no un diagnóstico. La lectura que queda en el caso es la del
médico (`lecturas_medico`), y el paciente nunca ve esta salida.

```bash
pip install -r requirements-ia.txt --index-url https://download.pytorch.org/whl/cpu
mysql -h 127.0.0.1 -u root -p mob < mob_mysql/migracion_006_estudios_ia.sql
python scripts/smoke_estudios.py    # subida + inferencia + veredicto
```

Qué es el modelo: ResNet18 con la última capa a cuatro salidas, afinada sobre
el dataset público de **resonancia magnética** cerebral con las clases
`glioma`, `meningioma`, `notumor` y `pituitary` (código original en
`modelo_tumores/src/`). Los pesos van en `modelo_tumores/pesos/best_model.pth`,
fuera de git por su tamaño (~43 MB). Inferencia en CPU: ~100 ms por imagen.

`mob/ia_tumores.py` replica el preprocesamiento de `predict.py` exactamente
(224×224, normalización de ImageNet). **Si se cambia acá y no allá, el modelo
recibe algo distinto de lo que vio al entrenar y falla en silencio.**

Tres límites que el sistema declara en cada lectura, en vez de esconderlos:

- **Modalidad.** La red vio resonancia. Si se sube una tomografía,
  `dentro_de_dominio` se apaga, la prioridad pasa a `indeterminado` y la UI
  muestra el aviso. La salida sigue apareciendo, pero marcada.
- **No hay clase "no sé".** El softmax siempre reparte 1.0 entre las cuatro
  clases, así venga una radiografía o una foto de una placa impresa. Una
  confianza del 100 % no dice que la entrada sea válida.
- **`notumor` no es alta médica.** La red mira un corte y sólo conoce tres
  tipos de tumor.

Las tablas están separadas a propósito: `estudios` guarda el archivo original
sin recomprimir (LONGBLOB; el escalado a 224×224 ocurre en memoria al inferir),
`lecturas_ia` guarda **una fila por corrida** con la versión y el hash de los
pesos —así se puede reprocesar con un modelo nuevo y comparar en vez de pisar—
y `lecturas_medico` guarda el veredicto humano, que además deja el registro de
aciertos y errores del modelo para poder medirlo con datos propios.

El endpoint de la imagen exige sesión médica: no hay URL pública.

---

## Pruebas

```bash
pytest -q      # 121 pruebas, sobre SQLite en memoria: no necesita MySQL
python scripts/smoke_citas.py           # cita y doble confirmación (necesita MySQL)
python scripts/smoke_estudios.py        # subida + red + veredicto (necesita MySQL)
python scripts/smoke_flujo_completo.py  # cita → código → asistencia → imagen → lectura
python scripts/smoke_plantel.py         # el alta de un médico entra sola en la agenda
```

Cubren la validación de teléfonos y carnets, la extracción SNNOOP10, el guardia
de vocabulario, el formateo de opciones hospitalarias, la tolerancia a fallos de
Zavu, la firma de los webhooks, la máquina de estados de Telegram, la asociación
entre canales y el flujo completo de los endpoints.

---

## Estructura

```
mob/
  main.py                    endpoints FastAPI
  conversacion.py            máquina de estados de Telegram/WhatsApp
  webhooks.py                webhook de entrada de Zavu (firma + verificación)
  config.py                  configuración desde variables de entorno
  db.py                      motor y sesiones SQLAlchemy
  models.py                  ORM mapeado a mob_mysql/init.sql
  schemas.py                 esquemas Pydantic
  validaciones.py            teléfono boliviano, texto de síntomas
  triage_service.py          orquestación del triage
  notificaciones.py          composición del mensaje al paciente  ← regla central
  zavu_client.py             transporte HTTP de Zavu
  repositorio_hospitales.py  consulta de capacidad hospitalaria
  intake_contrato.py         contrato esperado de intake_paciente
  auth.py                    hash de claves y tokens de sesión
  panel.py                   portal de paciente y de médico (citas incluidas)
  avance.py                  recorrido del paciente paso a paso
  db_medicos.py              motor de la base aparte `mob_medicos`
  models_medicos.py          ORM del portal médico
  ia_tumores.py              carga del modelo e inferencia sobre estudios
modelo_tumores/
  src/                       código original de entrenamiento del compañero
  pesos/best_model.pth       pesos (fuera de git, ~43 MB)
mob_mysql/
  init.sql, docker-compose.yml, .env.example
  migracion_00*.sql          migraciones idempotentes
  etl_oncology.py            scrapes de Firecrawl → CSV normalizado
  cargar_hospitales.py       CSV → capacidad_hospitalaria
  cargar_medicos_demo.py     médicos demo + cuentas del portal
datasets/oncology/           ONCOLOGY-DATA (raw, processed, docs)
dataset_a.py                 esquema SNNOOP10 + clasificar_riesgo + datos sintéticos
intake_paciente.py           extracción SNNOOP10 desde texto libre
tests/test_mob.py
```

---

## ⚠️ Piezas que hay que reconciliar

Los siguientes archivos **no existían en el repositorio** y se escribieron para
que el backend arranque. Si el equipo ya tiene versiones propias, hay que
reemplazarlas y revisar lo que dependa de ellas:

| Archivo | Qué revisar |
|---|---|
| `mob_mysql/init.sql` | **Ya reconciliado.** La base `mob` real tenía otro esquema; los modelos se alinearon con él (`casos.texto_sintomas_original`, `casos.fecha`, `pacientes.fecha_registro`, `casos.confianza_baja`) y los cambios están en `migracion_001_registro.sql`. |
| `mob_mysql/docker-compose.yml` | Alternativa en contenedor; el desarrollo actual usa el MySQL local. |
| `intake_paciente.py` | Extractor **por palabras clave**, no un modelo de lenguaje. Reemplazable sin tocar `mob`: ver `mob/intake_contrato.py`. |
| `mob/zavu_client.py` | La forma del payload y la autenticación son **supuestos**: no se contó con la documentación de Zavu. Confirmar antes de producción. |

Además, dos limitaciones del comportamiento actual que conviene tener presentes:

- Al cerrar un triage, las banderas sin información se cuentan como **ausentes**.
  Eso **subestima** el riesgo. El campo `campos_sin_informacion` de la respuesta
  dice cuáles fueron, para que el equipo médico sepa qué no se llegó a preguntar.
- `dataset_a.clasificar_riesgo()` suma banderas, pero **SNNOOP10 no es una
  escala aditiva**: una sola bandera de alto peso (papiledema, cefalea en
  trueno) ya obliga a estudio urgente. El conteo es una simplificación
  documentada en el propio `dataset_a.py`.
