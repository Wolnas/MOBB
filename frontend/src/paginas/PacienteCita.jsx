import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { confirmarCitaPaciente, verCita } from '../api'

function Sello({ ok, texto, pendiente }) {
  return (
    <div className={`sello${ok ? ' ok' : ''}`}>
      <span aria-hidden="true">{ok ? '✓' : '…'}</span>
      <p>{ok ? texto : pendiente}</p>
    </div>
  )
}

export default function PacienteCita() {
  const [cita, setCita] = useState(null)
  const [cargando, setCargando] = useState(true)
  const [error, setError] = useState(null)
  const [enviando, setEnviando] = useState(false)

  useEffect(() => {
    verCita()
      .then((r) => setCita(r.cita))
      .catch((e) => setError(e.message))
      .finally(() => setCargando(false))
  }, [])

  async function confirmar() {
    setEnviando(true)
    setError(null)
    try {
      const r = await confirmarCitaPaciente(cita.id)
      setCita(r.cita)
    } catch (e) {
      setError(e.message)
    } finally {
      setEnviando(false)
    }
  }

  if (cargando) return <div className="panel-pagina">Cargando…</div>

  if (!cita) {
    return (
      <div className="panel-pagina">
        <h1>Todavía no tenés una cita</h1>
        <p className="ayuda">
          Elegí un hospital con neurocirugía y te reservamos un horario.
        </p>
        <Link className="btn primario" to="/paciente/hospitales">
          Ver hospitales
        </Link>
      </div>
    )
  }

  const enFirme = cita.estado === 'confirmada'

  return (
    <div className="panel-pagina">
      <Link to="/paciente/avance" className="volver">
        ← Mi avance
      </Link>
      <p className="eyebrow">Tu cita</p>
      <h1>
        {enFirme
          ? 'Cita confirmada'
          : cita.confirmada_paciente
            ? 'Esperando al hospital'
            : 'Confirmá tu horario'}
      </h1>

      <div className={`tarjeta-cita${enFirme ? ' firme' : ''}`}>
        <div className="cita-hora">
          <strong>{cita.hora_legible}</strong>
          <span>{cita.fecha_legible}</span>
        </div>
        <div className="cita-datos">
          <p>
            <span>Hospital</span>
            {cita.hospital_nombre}
          </p>
          <p>
            <span>Profesional</span>
            {cita.doctor_nombre}
          </p>
          <p>
            <span>Código del doctor</span>
            {cita.doctor_codigo}
          </p>
          <p>
            <span>Costo</span>
            {cita.precio != null
              ? `${cita.precio} ${cita.moneda}`
              : 'A confirmar'}
          </p>
        </div>
      </div>

      <div className="grid-sellos">
        <Sello
          ok={cita.confirmada_paciente}
          texto="Confirmaste la cita"
          pendiente="Falta tu confirmación"
        />
        <Sello
          ok={cita.confirmada_medico}
          texto="El hospital confirmó"
          pendiente="El hospital todavía no confirmó"
        />
      </div>

      {error && <p className="error">{error}</p>}

      {!cita.confirmada_paciente && (
        <button
          type="button"
          className="btn primario"
          onClick={confirmar}
          disabled={enviando}
        >
          {enviando ? 'Confirmando…' : 'Sí, voy a asistir'}
        </button>
      )}

      {cita.confirmada_paciente && !cita.confirmada_medico && (
        <p className="ayuda">
          Ya confirmaste. Te avisamos apenas el hospital confirme el horario.
        </p>
      )}

      {enFirme && (
        <div className="bloque-ok">
          <p>
            Cita en firme con {cita.doctor_nombre}. Cuando te atiendan,
            confirmá la asistencia para que tu caso pase a evaluación.
          </p>
          <Link className="btn primario" to="/paciente/visita">
            Ya me atendieron
          </Link>
        </div>
      )}
    </div>
  )
}
