import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { avancePaciente, confirmarVisita, verCita } from '../api'

export default function PacienteVisita() {
  const navigate = useNavigate()
  const [cita, setCita] = useState(null)
  const [casoId, setCasoId] = useState(null)
  const [codigo, setCodigo] = useState('')
  const [resultado, setResultado] = useState(null)
  const [error, setError] = useState(null)
  const [enviando, setEnviando] = useState(false)

  useEffect(() => {
    Promise.all([verCita(), avancePaciente()])
      .then(([c, a]) => {
        setCita(c.cita)
        setCasoId(a.avance?.caso_id || null)
      })
      .catch((e) => setError(e.message))
  }, [])

  async function enviar(e) {
    e.preventDefault()
    setError(null)
    setEnviando(true)
    try {
      const r = await confirmarVisita({
        codigo,
        caso_id: casoId || undefined,
      })
      setResultado(r)
      if (r.ok) {
        setTimeout(() => navigate('/paciente/avance'), 1400)
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setEnviando(false)
    }
  }

  return (
    <div className="panel-pagina">
      <Link to="/paciente/avance" className="volver">
        ← Mi avance
      </Link>
      <p className="eyebrow">Asistencia</p>
      <h1>Registrar tu consulta</h1>
      <p className="ayuda">
        Al terminar la consulta, el equipo del hospital te da un código.
        Cargalo acá para que quede registrado que fuiste.
      </p>

      {cita && (
        <section className="bloque">
          <h3>Tu cita</h3>
          <p>
            {cita.hospital_nombre} · {cita.doctor_nombre}
          </p>
          <p className="meta-caso">
            {cita.fecha_legible} a las {cita.hora_legible}
          </p>
        </section>
      )}

      <form className="form-auth" onSubmit={enviar}>
        <label>
          Código que te dieron
          <input
            className="campo-codigo"
            value={codigo}
            onChange={(e) => setCodigo(e.target.value.toUpperCase())}
            placeholder="MOB-XXXX"
            autoComplete="off"
            required
          />
        </label>
        {error && <p className="error">{error}</p>}
        {resultado && (
          <p className={resultado.ok ? 'ok-msg' : 'error'}>{resultado.detalle}</p>
        )}
        <button type="submit" disabled={enviando || codigo.length < 3}>
          {enviando ? 'Verificando…' : 'Registrar asistencia'}
        </button>
      </form>

      <p className="ayuda">
        ¿No te dieron ningún código? Pedíselo al equipo que te atendió antes de
        irte; sin eso no podemos confirmar la consulta.
      </p>
    </div>
  )
}
