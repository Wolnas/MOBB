import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  guardarSesion,
  hospitalesParaRegistro,
  loginMedico,
  registrarMedico,
} from '../api'
import Marca from '../componentes/Marca'

export default function MedicoAuth() {
  const navigate = useNavigate()
  const [modo, setModo] = useState('login')
  const [error, setError] = useState(null)
  const [enviando, setEnviando] = useState(false)
  const [hospitales, setHospitales] = useState([])
  const [login, setLogin] = useState({ email: '', clave: '' })
  const [registro, setRegistro] = useState({
    nombre: '',
    apellido: '',
    email: '',
    hospital: '',
    clave: '',
    clave2: '',
  })

  useEffect(() => {
    hospitalesParaRegistro()
      .then((r) => setHospitales(r.hospitales))
      .catch(() => setHospitales([]))
  }, [])

  async function enviarLogin(e) {
    e.preventDefault()
    setError(null)
    setEnviando(true)
    try {
      const data = await loginMedico(login)
      guardarSesion(data)
      navigate('/medico/panel')
    } catch (err) {
      setError(err.message)
    } finally {
      setEnviando(false)
    }
  }

  async function enviarRegistro(e) {
    e.preventDefault()
    setError(null)
    if (registro.clave !== registro.clave2) {
      setError('Las claves no coinciden.')
      return
    }
    setEnviando(true)
    try {
      const data = await registrarMedico({
        nombre: registro.nombre,
        apellido: registro.apellido,
        email: registro.email,
        hospital: registro.hospital,
        clave: registro.clave,
      })
      guardarSesion(data)
      navigate('/medico/panel')
    } catch (err) {
      setError(err.message)
    } finally {
      setEnviando(false)
    }
  }

  return (
    <div className="auth-pagina medico-tema">
      <Link to="/" className="volver">
        ← Mob
      </Link>
      <div className="auth-tarjeta">
        <Marca a="/" chica />
        <p className="eyebrow">Equipo médico</p>
        <h1>Portal de evaluación</h1>
        <p className="ayuda">
          Portal exclusivo de neurocirugía. Confirmás las citas de tu hospital,
          subís el estudio y la red te da una segunda mirada para ordenar la
          prioridad; la lectura la firmás vos.
        </p>

        <div className="tabs">
          <button
            type="button"
            className={modo === 'login' ? 'activo' : ''}
            onClick={() => setModo('login')}
          >
            Iniciar sesión
          </button>
          <button
            type="button"
            className={modo === 'registro' ? 'activo' : ''}
            onClick={() => setModo('registro')}
          >
            Registrarme
          </button>
        </div>

        {modo === 'login' ? (
          <form className="form-auth" onSubmit={enviarLogin}>
            <label>
              Email
              <input
                type="email"
                value={login.email}
                onChange={(e) => setLogin({ ...login, email: e.target.value })}
                required
              />
            </label>
            <label>
              Clave
              <input
                type="password"
                value={login.clave}
                onChange={(e) => setLogin({ ...login, clave: e.target.value })}
                required
                minLength={6}
              />
            </label>
            {error && <p className="error">{error}</p>}
            <button type="submit" disabled={enviando}>
              {enviando ? 'Entrando…' : 'Entrar al panel'}
            </button>
          </form>
        ) : (
          <form className="form-auth" onSubmit={enviarRegistro}>
            <div className="fila">
              <label>
                Nombre
                <input
                  value={registro.nombre}
                  onChange={(e) =>
                    setRegistro({ ...registro, nombre: e.target.value })
                  }
                  required
                />
              </label>
              <label>
                Apellido
                <input
                  value={registro.apellido}
                  onChange={(e) =>
                    setRegistro({ ...registro, apellido: e.target.value })
                  }
                  required
                />
              </label>
            </div>
            <label>
              Email
              <input
                type="email"
                value={registro.email}
                onChange={(e) =>
                  setRegistro({ ...registro, email: e.target.value })
                }
                required
              />
            </label>
            <label>
              Hospital donde atendés
              <select
                value={registro.hospital}
                onChange={(e) =>
                  setRegistro({ ...registro, hospital: e.target.value })
                }
                required
              >
                <option value="">Elegí tu hospital…</option>
                {hospitales.map((h) => (
                  <option key={h.nombre_hospital} value={h.nombre_hospital}>
                    {h.nombre_hospital} — {h.departamento}
                  </option>
                ))}
              </select>
            </label>
            <p className="ayuda">
              Vas a ver y confirmar únicamente las citas de este hospital. Si el
              tuyo no aparece, todavía no está cargado en el sistema.
            </p>
            <div className="fila">
              <label>
                Clave
                <input
                  type="password"
                  value={registro.clave}
                  onChange={(e) =>
                    setRegistro({ ...registro, clave: e.target.value })
                  }
                  required
                  minLength={6}
                />
              </label>
              <label>
                Repetir
                <input
                  type="password"
                  value={registro.clave2}
                  onChange={(e) =>
                    setRegistro({ ...registro, clave2: e.target.value })
                  }
                  required
                  minLength={6}
                />
              </label>
            </div>
            {error && <p className="error">{error}</p>}
            <button type="submit" disabled={enviando}>
              {enviando ? 'Creando…' : 'Crear cuenta médica'}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
