import { useState } from 'react'
import { enviarTriage } from '../api'

/**
 * Cuestionario de triage en dos etapas.
 *
 * 1. Relato en texto libre: el backend extrae las banderas SNNOOP10 de ahí
 *    (`intake_paciente.procesar_mensaje`).
 * 2. Repreguntas: si falta información, el backend devuelve UNA pregunta por
 *    vez y aquí se responde con Sí / No / No sé.
 *
 * ⚠️  Esta pantalla NUNCA muestra `nivel_riesgo`, `n_red_flags` ni las
 *     banderas: son datos internos del equipo médico. El paciente sólo verá el
 *     mensaje redactado por el backend, en el componente Resultado.
 *
 * Fuente clínica de las preguntas: SNNOOP10 (Do et al., Neurology
 * 2019;92(3):134-144). El sistema orienta la derivación, no diagnostica.
 */
export default function Cuestionario({ paciente, alTerminar }) {
  const [relato, setRelato] = useState('')
  const [pregunta, setPregunta] = useState(null)
  const [casoId, setCasoId] = useState(null)
  const [error, setError] = useState(null)
  const [enviando, setEnviando] = useState(false)
  // El número y el total vienen del backend (`pregunta_numero`,
  // `preguntas_totales`), que los calcula desde la lista real de preguntas.
  // Hardcodearlos acá haría que agregar una pregunta al backend dejara el
  // contador mintiendo.
  const [numero, setNumero] = useState(0)
  const [total, setTotal] = useState(0)

  /** Envía un paso al backend y decide si sigue preguntando o termina. */
  async function paso(texto) {
    setError(null)
    setEnviando(true)
    try {
      const datos = await enviarTriage({
        paciente_id: paciente.id,
        texto_sintomas: texto,
        ...(casoId ? { caso_id: casoId } : {}),
      })
      setCasoId(datos.caso.id)
      setTotal(datos.preguntas_totales || 0)

      if (datos.completado) {
        alTerminar(datos)
        return
      }
      setPregunta(datos.pregunta)
      setNumero(datos.pregunta_numero || 0)
    } catch (e) {
      setError(e.message)
    } finally {
      setEnviando(false)
    }
  }

  function enviarRelato(evento) {
    evento.preventDefault()
    if (relato.trim().length < 3) {
      setError('Contanos un poco más sobre lo que sentís.')
      return
    }
    paso(relato.trim())
  }

  // --- Etapa 2: repreguntas -------------------------------------------------
  if (pregunta) {
    return (
      <section className="tarjeta">
        <h2>Una pregunta más</h2>
        <p className="ayuda">
          Pregunta {numero} de {total} — nos ayuda a orientarte mejor.
        </p>

        <div
          className="barra-progreso"
          role="progressbar"
          aria-valuenow={numero}
          aria-valuemin={0}
          aria-valuemax={total}
        >
          <div
            className="barra-progreso-relleno"
            style={{ width: total ? `${(numero / total) * 100}%` : '0%' }}
          />
        </div>

        <p className="pregunta">{pregunta}</p>

        <div className="botones-respuesta">
          <button onClick={() => paso('sí')} disabled={enviando}>
            Sí
          </button>
          <button onClick={() => paso('no')} disabled={enviando}>
            No
          </button>
          {/* "No sé" es una respuesta legítima: el backend deja la bandera sin
              resolver y marca el caso con confianza baja, en vez de forzar un
              dato que el paciente no tiene. */}
          <button
            className="secundario"
            onClick={() => paso('no sé')}
            disabled={enviando}
          >
            No sé
          </button>
        </div>

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </section>
    )
  }

  // --- Etapa 1: relato en texto libre ---------------------------------------
  return (
    <form className="tarjeta" onSubmit={enviarRelato}>
      <h2>Contanos qué sentís</h2>
      <p className="ayuda">
        Escribí con tus palabras cómo es tu dolor de cabeza: cuándo empezó, cómo
        apareció, si notaste algo más junto con el dolor.
      </p>

      <textarea
        rows={6}
        value={relato}
        onChange={(e) => setRelato(e.target.value)}
        placeholder="Por ejemplo: me empezó de repente ayer a la noche, nunca me había dolido así, y desde entonces veo borroso…"
        required
      />

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      <button type="submit" disabled={enviando}>
        {enviando ? 'Enviando…' : 'Continuar'}
      </button>
    </form>
  )
}
