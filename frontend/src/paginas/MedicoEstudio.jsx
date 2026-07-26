import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  estadoModeloIA,
  estudiosDePaciente,
  registrarEvaluacion,
  registrarLecturaMedico,
  subirEstudio,
  urlImagenEstudio,
} from '../api'

const MODALIDADES = [
  { id: 'resonancia', etiqueta: 'Resonancia magnética' },
  { id: 'tomografia', etiqueta: 'Tomografía computarizada' },
  { id: 'otro', etiqueta: 'Otra' },
]

const INDICACIONES = [
  { id: 'resonancia', etiqueta: 'Resonancia magnética' },
  { id: 'tomografia', etiqueta: 'Tomografía computarizada' },
  { id: 'ninguno', etiqueta: 'Sin estudio de imagen' },
]

const TEXTO_PRIORIDAD = {
  prioritario: 'Mirar primero',
  revisar: 'Revisar',
  sin_hallazgo: 'Sin patrón detectado',
  indeterminado: 'Sin señal utilizable',
}

function BarrasProbabilidad({ probabilidades, clase }) {
  const orden = Object.entries(probabilidades || {}).sort((a, b) => b[1] - a[1])
  return (
    <ul className="barras-prob">
      {orden.map(([nombre, valor]) => (
        <li key={nombre} className={nombre === clase ? 'destacada' : ''}>
          <span className="barra-nombre">{nombre}</span>
          <span className="barra-pista">
            <span
              className="barra-relleno"
              style={{ width: `${Math.round(valor * 100)}%` }}
            />
          </span>
          <span className="barra-valor">{(valor * 100).toFixed(1)}%</span>
        </li>
      ))}
    </ul>
  )
}

function Vista({ estudioId }) {
  const [url, setUrl] = useState(null)
  useEffect(() => {
    let vigente = true
    let creada = null
    urlImagenEstudio(estudioId)
      .then((u) => {
        creada = u
        if (vigente) setUrl(u)
      })
      .catch(() => {})
    return () => {
      vigente = false
      if (creada) URL.revokeObjectURL(creada)
    }
  }, [estudioId])

  if (!url) return <div className="vista-estudio vacia">Cargando imagen…</div>
  return <img className="vista-estudio" src={url} alt="Estudio cargado" />
}

function TarjetaEstudio({ estudio, onVeredicto }) {
  const lectura = estudio.lectura_ia
  const [veredicto, setVeredicto] = useState(
    estudio.lectura_medico?.veredicto || '',
  )
  const [hallazgo, setHallazgo] = useState(estudio.lectura_medico?.hallazgo || '')
  const [notas, setNotas] = useState(estudio.lectura_medico?.notas || '')
  const [guardando, setGuardando] = useState(false)

  async function guardar(e) {
    e.preventDefault()
    setGuardando(true)
    try {
      await onVeredicto(estudio.id, { veredicto, hallazgo, notas })
    } finally {
      setGuardando(false)
    }
  }

  return (
    <article className="bloque estudio-item">
      <div className="estudio-grid">
        <Vista estudioId={estudio.id} />

        <div>
          <p className="eyebrow">
            {estudio.modalidad} · {estudio.ancho_px}×{estudio.alto_px} ·{' '}
            {(estudio.tamano_bytes / 1024).toFixed(0)} KB
          </p>
          <h3>{estudio.nombre_archivo}</h3>

          {!lectura && (
            <p className="ayuda">
              {estudio.detalle_error || 'Sin lectura automática.'}
            </p>
          )}

          {lectura && (
            <>
              <p className={`pastilla-prioridad ${lectura.prioridad}`}>
                {TEXTO_PRIORIDAD[lectura.prioridad] || lectura.prioridad}
              </p>
              <p className="lectura-clase">{lectura.etiqueta}</p>
              <BarrasProbabilidad
                probabilidades={lectura.probabilidades}
                clase={lectura.clase_predicha}
              />
              {lectura.aviso && <p className="aviso-ia">{lectura.aviso}</p>}
              <p className="meta-caso">
                {lectura.modelo_nombre} v{lectura.modelo_version} ·{' '}
                {lectura.latencia_ms} ms
              </p>
            </>
          )}
        </div>
      </div>

      <form className="form-veredicto" onSubmit={guardar}>
        <p className="ayuda">
          Tu lectura es la que queda en el caso. La red solo ordena la cola.
        </p>
        <div className="fila">
          <label>
            Veredicto
            <select
              value={veredicto}
              onChange={(e) => setVeredicto(e.target.value)}
              required
            >
              <option value="">Elegir…</option>
              <option value="concuerda">Concuerdo con la sugerencia</option>
              <option value="no_concuerda">No concuerdo</option>
              <option value="no_concluyente">No concluyente</option>
            </select>
          </label>
          <label>
            Hallazgo
            <input
              value={hallazgo}
              onChange={(e) => setHallazgo(e.target.value)}
              maxLength={120}
              placeholder="Ej.: lesión frontal derecha"
            />
          </label>
        </div>
        <label>
          Notas
          <textarea
            value={notas}
            onChange={(e) => setNotas(e.target.value)}
            placeholder="Observaciones para el informe"
          />
        </label>
        <button type="submit" disabled={guardando || !veredicto}>
          {guardando ? 'Guardando…' : 'Guardar mi lectura'}
        </button>
      </form>
    </article>
  )
}

function FormEvaluacion({ pacienteId, onGuardada }) {
  const [diagnostico, setDiagnostico] = useState('')
  const [indicacion, setIndicacion] = useState('resonancia')
  const [notas, setNotas] = useState('')
  const [guardando, setGuardando] = useState(false)
  const [error, setError] = useState(null)

  async function guardar(e) {
    e.preventDefault()
    setError(null)
    setGuardando(true)
    try {
      const r = await registrarEvaluacion({
        paciente_id: Number(pacienteId),
        diagnostico_presuntivo: diagnostico,
        indicacion,
        notas: notas || undefined,
      })
      setDiagnostico('')
      setNotas('')
      onGuardada(r)
    } catch (err) {
      setError(err.message)
    } finally {
      setGuardando(false)
    }
  }

  return (
    <form className="bloque" onSubmit={guardar}>
      <h2>Evaluación y derivación</h2>
      <p className="ayuda">
        Tu impresión de la consulta y qué estudio pedís. El paciente no ve este
        texto.
      </p>
      <label>
        Diagnóstico presuntivo
        <input
          value={diagnostico}
          onChange={(e) => setDiagnostico(e.target.value)}
          placeholder="Cefalea con signos de foco, descartar lesión ocupante"
          maxLength={200}
          required
        />
      </label>
      <div className="fila">
        <label>
          Estudio que pedís
          <select
            value={indicacion}
            onChange={(e) => setIndicacion(e.target.value)}
          >
            {INDICACIONES.map((i) => (
              <option key={i.id} value={i.id}>
                {i.etiqueta}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label>
        Notas (opcional)
        <textarea
          value={notas}
          onChange={(e) => setNotas(e.target.value)}
          rows={3}
        />
      </label>
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={guardando || diagnostico.length < 3}>
        {guardando ? 'Guardando…' : 'Registrar y derivar'}
      </button>
    </form>
  )
}

export default function MedicoEstudio() {
  const { pacienteId } = useParams()
  const entrada = useRef(null)
  const [modelo, setModelo] = useState(null)
  const [paciente, setPaciente] = useState(null)
  const [estudios, setEstudios] = useState([])
  const [evaluaciones, setEvaluaciones] = useState([])
  const [modalidad, setModalidad] = useState('resonancia')
  const [archivo, setArchivo] = useState(null)
  const [subiendo, setSubiendo] = useState(false)
  const [error, setError] = useState(null)
  const [aviso, setAviso] = useState(null)

  const derivacionAbierta = evaluaciones.find(
    (e) => e.estado === 'espera_estudio',
  )

  function cargar() {
    estudiosDePaciente(pacienteId)
      .then((r) => {
        setEstudios(r.estudios)
        setEvaluaciones(r.evaluaciones || [])
        setPaciente(r.paciente || null)
      })
      .catch((e) => setError(e.message))
  }

  useEffect(() => {
    estadoModeloIA().then(setModelo).catch(() => setModelo(null))
    cargar()
  }, [pacienteId])

  async function enviar(e) {
    e.preventDefault()
    if (!archivo) return
    setError(null)
    setAviso(null)
    setSubiendo(true)
    try {
      const r = await subirEstudio({
        archivo,
        pacienteId: Number(pacienteId),
        evaluacionId: derivacionAbierta?.id,
        modalidad,
      })
      if (r.aviso) setAviso(r.aviso)
      setArchivo(null)
      if (entrada.current) entrada.current.value = ''
      cargar()
    } catch (err) {
      setError(err.message)
    } finally {
      setSubiendo(false)
    }
  }

  async function guardarVeredicto(estudioId, datos) {
    await registrarLecturaMedico(estudioId, datos)
    setAviso('Lectura registrada.')
    cargar()
  }

  return (
    <div className="panel-pagina ancho medico-tema">
      <Link to="/medico/panel" className="volver">
        ← Panel médico
      </Link>
      <p className="eyebrow">
        Evaluación · {paciente?.nombre || `paciente #${pacienteId}`}
      </p>
      <h1>Diagnóstico, estudio y lectura asistida</h1>

      {modelo && (
        <p className={`estado-modelo ${modelo.disponible ? 'ok' : 'off'}`}>
          {modelo.disponible
            ? `Red cargada: ${modelo.nombre} v${modelo.version}, entrenada con ${modelo.modalidad_entrenamiento}.`
            : `Red no disponible. ${modelo.detalle || ''}`}
        </p>
      )}

      <FormEvaluacion
        pacienteId={pacienteId}
        onGuardada={(r) => {
          setAviso(r.siguiente_paso)
          if (r.evaluacion?.indicacion && r.evaluacion.indicacion !== 'ninguno') {
            setModalidad(r.evaluacion.indicacion)
          }
          cargar()
        }}
      />

      {evaluaciones.length > 0 && (
        <section className="bloque">
          <h2>Evaluaciones registradas</h2>
          <ul className="lista-evaluaciones">
            {evaluaciones.map((e) => (
              <li key={e.id}>
                <strong>{e.diagnostico_presuntivo}</strong>
                <span className="meta-caso">
                  {e.indicacion === 'ninguno'
                    ? 'Sin pedido de imagen'
                    : `Pidió ${e.indicacion}`}
                  {' · '}
                  {e.estado === 'espera_estudio' ? 'esperando estudio' : e.estado}
                </span>
                {e.notas && <p className="ayuda">{e.notas}</p>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <form className="bloque form-subida" onSubmit={enviar}>
        <h2>Subir estudio</h2>
        {derivacionAbierta ? (
          <p className="ayuda">
            Se va a asociar a tu pedido de {derivacionAbierta.indicacion}:{' '}
            {derivacionAbierta.diagnostico_presuntivo}
          </p>
        ) : (
          <p className="ayuda">
            Sin derivación abierta; el estudio queda suelto en la historia.
          </p>
        )}
        <div className="fila">
          <label>
            Archivo (JPG o PNG, sin recomprimir)
            <input
              ref={entrada}
              type="file"
              accept="image/jpeg,image/png"
              onChange={(e) => setArchivo(e.target.files?.[0] || null)}
              required
            />
          </label>
          <label>
            Modalidad
            <select
              value={modalidad}
              onChange={(e) => setModalidad(e.target.value)}
            >
              {MODALIDADES.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.etiqueta}
                </option>
              ))}
            </select>
          </label>
        </div>
        <button type="submit" disabled={subiendo || !archivo}>
          {subiendo ? 'Subiendo y analizando…' : 'Subir y analizar'}
        </button>
      </form>

      {error && <p className="error">{error}</p>}
      {aviso && <p className="ok-msg">{aviso}</p>}

      {estudios.length === 0 ? (
        <p className="ayuda">Este paciente todavía no tiene estudios cargados.</p>
      ) : (
        estudios.map((e) => (
          <TarjetaEstudio key={e.id} estudio={e} onVeredicto={guardarVeredicto} />
        ))
      )}
    </div>
  )
}
