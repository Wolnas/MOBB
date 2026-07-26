import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { enviarTriage, leerSesion } from '../api'

export default function PacienteCuestionario() {
  const navigate = useNavigate()
  const sesion = leerSesion()
  const pacienteId = sesion?.perfil?.id

  const [texto, setTexto] = useState('')
  const [casoId, setCasoId] = useState(null)
  const [pregunta, setPregunta] = useState(null)
  const [progreso, setProgreso] = useState(null)
  const [mensaje, setMensaje] = useState(null)
  const [error, setError] = useState(null)
  const [enviando, setEnviando] = useState(false)

  async function enviar(textoSintomas) {
    setError(null)
    setEnviando(true)
    try {
      const r = await enviarTriage({
        paciente_id: pacienteId,
        texto_sintomas: textoSintomas,
        caso_id: casoId || undefined,
      })
      setCasoId(r.caso.id)
      setProgreso({
        n: r.pregunta_numero,
        total: r.preguntas_totales,
      })
      if (r.completado) {
        setMensaje(r.mensaje_enviado)
        setPregunta(null)
      } else {
        setPregunta(r.pregunta)
        setTexto('')
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setEnviando(false)
    }
  }

  if (!pacienteId) {
    return <p className="error">Sesión inválida.</p>
  }

  if (mensaje) {
    return (
      <div className="panel-pagina">
        <p className="eyebrow">Orientación</p>
        <h1>Listo por ahora</h1>
        <div className="mensaje">{mensaje}</div>
        <p className="ayuda">
          El siguiente paso es elegir en qué hospital con neurocirugía querés
          atenderte. Reservamos el horario y avisamos al hospital.
        </p>
        <div className="acciones-fila">
          <Link className="btn primario" to="/paciente/hospitales">
            Elegir hospital
          </Link>
          <Link className="btn fantasma" to="/paciente/avance">
            Volver a mi avance
          </Link>
        </div>
      </div>
    )
  }

  return (
    <div className="panel-pagina">
      <Link to="/paciente/avance" className="volver">
        ← Mi avance
      </Link>
      <p className="eyebrow">Cuestionario</p>
      <h1>{pregunta ? 'Una pregunta más' : 'Contanos tu dolor'}</h1>

      {progreso?.n && (
        <div className="barra-progreso">
          <div
            className="barra-progreso-relleno"
            style={{
              width: `${Math.min(100, (progreso.n / progreso.total) * 100)}%`,
            }}
          />
        </div>
      )}

      {pregunta ? (
        <>
          <p className="pregunta">{pregunta}</p>
          <div className="botones-respuesta">
            <button type="button" disabled={enviando} onClick={() => enviar('sí')}>
              Sí
            </button>
            <button type="button" disabled={enviando} onClick={() => enviar('no')}>
              No
            </button>
            <button
              type="button"
              className="secundario"
              disabled={enviando}
              onClick={() => enviar('no sé')}
            >
              No sé
            </button>
          </div>
        </>
      ) : (
        <form
          className="form-auth"
          onSubmit={(e) => {
            e.preventDefault()
            enviar(texto)
          }}
        >
          <label>
            Relato
            <textarea
              value={texto}
              onChange={(e) => setTexto(e.target.value)}
              required
              minLength={3}
              placeholder="Cuándo empezó, cómo apareció, qué más notaste…"
            />
          </label>
          <button type="submit" disabled={enviando}>
            {enviando ? 'Enviando…' : 'Continuar'}
          </button>
        </form>
      )}

      {error && <p className="error">{error}</p>}
      <button
        type="button"
        className="btn fantasma chico"
        onClick={() => navigate('/paciente/avance')}
      >
        Guardar y salir
      </button>
    </div>
  )
}
