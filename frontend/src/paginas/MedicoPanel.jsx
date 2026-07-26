import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  asignarCaso,
  cerrarSesion,
  confirmarCitaMedico,
  leerSesion,
  panelMedico,
} from '../api'
import Marca from '../componentes/Marca'

export default function MedicoPanel() {
  const navigate = useNavigate()
  const sesion = leerSesion()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [aviso, setAviso] = useState(null)

  function cargar() {
    panelMedico()
      .then(setData)
      .catch((e) => setError(e.message))
  }

  useEffect(() => {
    cargar()
  }, [])

  function salir() {
    cerrarSesion()
    navigate('/medico')
  }

  async function tomar(casoId) {
    setAviso(null)
    try {
      await asignarCaso(casoId)
      setAviso(`Caso ${casoId} asignado a tu cola.`)
      cargar()
    } catch (e) {
      setAviso(e.message)
    }
  }

  async function confirmarCita(citaId) {
    setAviso(null)
    try {
      const r = await confirmarCitaMedico(citaId)
      setAviso(r.instruccion || 'Cita confirmada.')
      cargar()
    } catch (e) {
      setAviso(e.message)
    }
  }

  const nombre =
    data?.medico?.nombre || sesion?.perfil?.nombre || 'Doctor/a'

  return (
    <div className="panel-pagina ancho medico-tema">
      <header className="panel-top">
        <div>
          <Marca a="/medico/panel" chica />
          <p className="eyebrow">Portal médico</p>
          <h1>Dr/a. {nombre}</h1>
          <p className="ayuda">
            {data?.medico?.especialidad} · {data?.medico?.hospital}
            {data?.medico?.codigo ? ` · ${data.medico.codigo}` : ''}
          </p>
        </div>
        <button type="button" className="btn fantasma chico" onClick={salir}>
          Cerrar sesión
        </button>
      </header>

      {error && <p className="error">{error}</p>}
      {aviso && <p className="ok-msg">{aviso}</p>}

      {data && (
        <>
          <section className="bloque como-funciona">
            <h2>Cómo funciona Mob</h2>
            <ol className="pasos-medico">
              {data.como_funciona.map((p) => (
                <li key={p.paso}>
                  <span>{String(p.paso).padStart(2, '0')}</span>
                  <div>
                    <strong>{p.titulo}</strong>
                    <p>{p.texto}</p>
                  </div>
                </li>
              ))}
            </ol>
          </section>

          <section className="bloque">
            <h2>Citas por confirmar</h2>
            <p className="ayuda">
              El paciente eligió tu hospital. La cita queda en firme cuando vos
              y el paciente la confirman.
            </p>
            {(data.citas_pendientes || []).length === 0 ? (
              <p className="ayuda">No hay citas esperando confirmación.</p>
            ) : (
              <div className="grid-citas">
                {data.citas_pendientes.map((c) => (
                  <article key={c.id} className="cita-item">
                    <div className="cita-hora chica">
                      <strong>{c.hora_legible}</strong>
                      <span>{c.fecha_legible}</span>
                    </div>
                    <div>
                      <h3>{c.paciente_nombre}</h3>
                      <p>{c.hospital_nombre}</p>
                      <p className="meta-caso">
                        {c.confirmada_paciente
                          ? 'Paciente confirmó'
                          : 'Paciente aún no confirmó'}
                        {c.caso_id ? ` · caso #${c.caso_id}` : ''}
                      </p>
                    </div>
                    <button
                      type="button"
                      className="btn primario chico"
                      onClick={() => confirmarCita(c.id)}
                      disabled={c.confirmada_medico}
                    >
                      {c.confirmada_medico ? 'Confirmada' : 'Confirmar'}
                    </button>
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="bloque">
            <h2>Agenda confirmada</h2>
            <p className="ayuda">
              Entregale el código al paciente cuando lo atiendas. Con eso él
              registra la asistencia y el caso te llega para evaluar.
            </p>
            {(data.agenda || []).length === 0 ? (
              <p className="ayuda">No tenés citas en firme todavía.</p>
            ) : (
              <div className="grid-citas">
                {data.agenda.map((c) => (
                  <article key={c.id} className="cita-item">
                    <div className="cita-hora chica">
                      <strong>{c.hora_legible}</strong>
                      <span>{c.fecha_legible}</span>
                    </div>
                    <div>
                      <h3>{c.paciente_nombre}</h3>
                      <p className="meta-caso">
                        {c.asistencia_registrada
                          ? 'Asistencia registrada'
                          : 'Esperando que cargue el código'}
                      </p>
                      <p className="codigo-asistencia">
                        <span>Código</span>
                        <code>{c.codigo_asistencia || '—'}</code>
                      </p>
                    </div>
                    <Link
                      className="btn fantasma chico"
                      to={`/medico/paciente/${c.paciente_id}/estudios`}
                    >
                      Evaluar
                    </Link>
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="bloque">
            <h2>Casos en espera de evaluación</h2>
            <p className="ayuda">
              Pacientes de tu hospital con asistencia verificada. Acá sí ves el
              nivel interno del triage (no lo ve el paciente).
            </p>
            <div className="lista-casos">
              {data.casos_en_espera.length === 0 && (
                <p className="ayuda">Todavía no hay casos en espera.</p>
              )}
              {data.casos_en_espera.map((c) => (
                <article key={c.visita_id} className="caso-item">
                  <div>
                    <h3>{c.paciente_nombre}</h3>
                    <p>
                      {c.edad} años · {c.departamento || 'sin depto'} · visita en{' '}
                      {c.hospital_visita}
                    </p>
                    <p className="meta-caso">
                      Riesgo interno: <strong>{c.nivel_riesgo || '—'}</strong> ·
                      banderas: {c.n_red_flags ?? '—'} · caso #{c.caso_id || '—'}
                    </p>
                  </div>
                  <div className="acciones-caso">
                    {c.caso_id && (
                      <button
                        type="button"
                        className="btn primario chico"
                        onClick={() => tomar(c.caso_id)}
                      >
                        Tomar caso
                      </button>
                    )}
                    <Link
                      className="btn fantasma chico"
                      to={`/medico/paciente/${c.paciente_id}/estudios`}
                    >
                      Estudios
                    </Link>
                  </div>
                </article>
              ))}
            </div>
          </section>

          <section className="bloque">
            <h2>Mis asignaciones</h2>
            {data.mis_asignaciones.length === 0 ? (
              <p className="ayuda">Aún no tomaste ningún caso.</p>
            ) : (
              <ul className="lista-codigos">
                {data.mis_asignaciones.map((a) => (
                  <li key={a.id}>
                    Caso #{a.caso_id} · paciente {a.paciente_id} · {a.estado}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="bloque proximo">
            <h2>Próximamente en este panel</h2>
            <ul>
              {data.proximamente.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  )
}
