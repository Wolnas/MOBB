import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { avancePaciente, elegirHospital, hospitalesNeuro } from '../api'

export default function PacienteHospitales() {
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [casoId, setCasoId] = useState(null)
  const [elegido, setElegido] = useState(null)
  const [confirmacion, setConfirmacion] = useState(null)
  const [error, setError] = useState(null)
  const [enviando, setEnviando] = useState(false)

  useEffect(() => {
    Promise.all([hospitalesNeuro(), avancePaciente()])
      .then(([h, a]) => {
        setData(h)
        setCasoId(a.avance?.caso_id || null)
      })
      .catch((e) => setError(e.message))
  }, [])

  async function reservar() {
    if (!elegido) return
    setError(null)
    setEnviando(true)
    try {
      const r = await elegirHospital({
        hospital_nombre: elegido,
        caso_id: casoId || undefined,
      })
      setConfirmacion(r)
    } catch (e) {
      setError(e.message)
    } finally {
      setEnviando(false)
    }
  }

  if (confirmacion) {
    const c = confirmacion.cita
    return (
      <div className="panel-pagina">
        <section className="exito-cita">
          <div className="exito-marca" aria-hidden="true">
            ✓
          </div>
          <p className="eyebrow">Aviso enviado</p>
          <h1>Perfecto, ya avisamos al hospital</h1>
          <p className="lead-oscuro">{confirmacion.aviso}</p>

          <div className="cita-resumen">
            <div>
              <span>Hospital</span>
              <strong>{c.hospital_nombre}</strong>
            </div>
            <div>
              <span>Profesional</span>
              <strong>{c.doctor_nombre}</strong>
            </div>
            <div>
              <span>Fecha</span>
              <strong>{c.fecha_legible}</strong>
            </div>
            <div>
              <span>Hora</span>
              <strong>{c.hora_legible}</strong>
            </div>
            <div>
              <span>Costo</span>
              <strong>{c.precio ?? 'A confirmar'}</strong>
            </div>
          </div>

          <p className="ayuda">{confirmacion.siguiente_paso}</p>
          <div className="acciones-fila">
            <button
              type="button"
              className="btn primario"
              onClick={() => navigate('/paciente/cita')}
            >
              Confirmar mi cita
            </button>
            <Link className="btn fantasma" to="/paciente/avance">
              Ver mi avance
            </Link>
          </div>
        </section>
      </div>
    )
  }

  return (
    <div className="panel-pagina ancho">
      <Link to="/paciente/avance" className="volver">
        ← Mi avance
      </Link>
      <p className="eyebrow">Derivación</p>
      <h1>Elegí dónde querés atenderte</h1>
      <p className="ayuda">
        Hospitales con neurocirugía en {data?.departamento || '…'}, con los
        datos publicados por cada institución. No están ordenados por
        preferencia: elegí el que mejor te quede. "Por confirmar" significa que
        la web del hospital no detalla el servicio.
      </p>

      {error && <p className="error">{error}</p>}

      <div className="grid-hospitales">
        {(data?.hospitales || []).map((h) => {
          const activo = elegido === h.nombre_hospital
          const equipo = h.profesionales || []
          return (
            <button
              type="button"
              key={h.id}
              className={`carta-hospital${activo ? ' activa' : ''}`}
              onClick={() => setElegido(h.nombre_hospital)}
              disabled={equipo.length === 0}
              aria-pressed={activo}
            >
              <span className="carta-check" aria-hidden="true">
                {activo ? '✓' : ''}
              </span>
              <h2>{h.nombre_hospital}</h2>
              <p className="tags">
                <span className="tag">{h.especialidad}</span>
                {h.tipo_gestion && (
                  <span className="tag suave">{h.tipo_gestion}</span>
                )}
                {!h.neurocirugia_verificada && (
                  <span className="tag aviso" title="La web del hospital no lo publica">
                    Por confirmar
                  </span>
                )}
              </p>
              {h.direccion && <p className="dato">{h.direccion}</p>}
              <dl>
                <div>
                  <dt>Horario</dt>
                  <dd>{h.horario_atencion || 'No publicado'}</dd>
                </div>
                <div>
                  <dt>
                    {equipo.length === 1 ? 'Profesional' : 'Profesionales'}
                  </dt>
                  <dd>
                    {equipo.length === 0 ? (
                      'Sin cupos'
                    ) : (
                      <ul className="lista-plantel">
                        {equipo.map((p) => (
                          <li key={p.codigo}>{p.nombre}</li>
                        ))}
                      </ul>
                    )}
                  </dd>
                </div>
                {h.telefono && (
                  <div>
                    <dt>Teléfono</dt>
                    <dd>{h.telefono}</dd>
                  </div>
                )}
                {h.ciudad && (
                  <div>
                    <dt>Ciudad</dt>
                    <dd>{h.ciudad}</dd>
                  </div>
                )}
              </dl>
              <small>Fuente: {h.fuente}</small>
            </button>
          )
        })}
        {data && data.hospitales.length === 0 && (
          <p className="ayuda">
            Todavía no hay hospitales con neurocirugía cargados para tu zona.
          </p>
        )}
      </div>

      {data?.hospitales?.length > 0 && (
        <div className="barra-accion">
          <p>
            {elegido ? (
              <>
                Seleccionado: <strong>{elegido}</strong>
              </>
            ) : (
              'Elegí un hospital para continuar'
            )}
          </p>
          <button
            type="button"
            className="btn primario"
            disabled={!elegido || enviando}
            onClick={reservar}
          >
            {enviando ? 'Reservando…' : 'Solicitar cita aquí'}
          </button>
        </div>
      )}
    </div>
  )
}
