import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { avancePaciente, cerrarSesion, leerSesion } from '../api'
import Marca from '../componentes/Marca'

export default function PacienteAvance() {
  const navigate = useNavigate()
  const sesion = leerSesion()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    avancePaciente()
      .then(setData)
      .catch((e) => setError(e.message))
  }, [])

  function salir() {
    cerrarSesion()
    navigate('/paciente')
  }

  const avance = data?.avance
  const nombre = data?.paciente?.nombre || sesion?.perfil?.nombre || ''

  return (
    <div className="panel-pagina ancho">
      <header className="panel-top">
        <div>
          <Marca a="/paciente/avance" chica />
          <p className="eyebrow">Perfil paciente</p>
          <h1>Hola, {nombre}</h1>
        </div>
        <button type="button" className="btn fantasma chico" onClick={salir}>
          Cerrar sesión
        </button>
      </header>

      {error && <p className="error">{error}</p>}

      {avance && (
        <>
          <section className="avance-hero">
            <p className="eyebrow">Tu avance</p>
            <h2>{avance.mensaje}</h2>
            {avance.cta && avance.cta.accion !== 'esperar' && (
              <Link className="btn primario" to={avance.cta.ruta}>
                {avance.cta.etiqueta}
              </Link>
            )}
            {avance.cta?.accion === 'esperar' && (
              <p className="pill-espera">{avance.cta.etiqueta}</p>
            )}
          </section>

          <ol className="timeline">
            {avance.timeline.map((paso) => (
              <li key={paso.id} className={`tl-${paso.estado}`}>
                <div className="tl-punto" />
                <div>
                  <strong>{paso.titulo}</strong>
                  <p>{paso.descripcion}</p>
                </div>
              </li>
            ))}
          </ol>

          <div className="grid-bloques">
          {avance.cita && (
            <section className="bloque">
              <h3>Tu cita</h3>
              <p className="cita-linea">
                <strong>
                  {avance.cita.fecha_legible} · {avance.cita.hora_legible}
                </strong>
                <span>
                  {avance.cita.hospital_nombre} — {avance.cita.doctor_nombre}
                </span>
              </p>
              <p className="confirmaciones">
                <span className={avance.cita.confirmada_paciente ? 'ok' : ''}>
                  {avance.cita.confirmada_paciente ? '✓' : '○'} Vos
                </span>
                <span className={avance.cita.confirmada_medico ? 'ok' : ''}>
                  {avance.cita.confirmada_medico ? '✓' : '○'} Hospital
                </span>
              </p>
              <Link to="/paciente/cita">Ver detalle de la cita</Link>
            </section>
          )}

          {avance.visita && (
            <section className="bloque">
              <h3>Última visita reportada</h3>
              <p>
                {avance.visita.hospital_nombre} · {avance.visita.doctor_codigo}
                {avance.visita.doctor_nombre
                  ? ` (${avance.visita.doctor_nombre})`
                  : ''}
              </p>
              <p className={`estado-visita ${avance.visita.resultado}`}>
                {avance.visita.resultado === 'validada'
                  ? 'Verificada'
                  : avance.visita.resultado === 'rechazada'
                    ? 'No verificada'
                    : 'Pendiente'}
                {avance.visita.detalle ? ` — ${avance.visita.detalle}` : ''}
              </p>
            </section>
          )}
          </div>

          <nav className="atajos">
            <Link to="/paciente/cuestionario">Cuestionario</Link>
            <Link to="/paciente/hospitales">Hospitales</Link>
            <Link to="/paciente/cita">Mi cita</Link>
            <Link to="/paciente/visita">Confirmar asistencia</Link>
          </nav>
        </>
      )}
    </div>
  )
}
