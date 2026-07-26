import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  guardarSesion,
  loginPaciente,
  registrarPaciente,
} from '../api'
import Marca from '../componentes/Marca'

const DEPARTAMENTOS = [
  'Santa Cruz',
  'La Paz',
  'Cochabamba',
  'Chuquisaca',
  'Oruro',
  'Potosí',
  'Tarija',
  'Beni',
  'Pando',
]

export default function PacienteAuth() {
  const navigate = useNavigate()
  const [modo, setModo] = useState('login')
  const [error, setError] = useState(null)
  const [enviando, setEnviando] = useState(false)

  const [login, setLogin] = useState({ identificador: '', clave: '' })
  const [registro, setRegistro] = useState({
    nombre: '',
    apellido: '',
    carnet: '',
    edad: '',
    telefono: '',
    departamento: 'Santa Cruz',
    clave: '',
    clave2: '',
  })

  async function enviarLogin(e) {
    e.preventDefault()
    setError(null)
    setEnviando(true)
    try {
      const data = await loginPaciente(login)
      guardarSesion(data)
      navigate('/paciente/avance')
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
      const data = await registrarPaciente({
        nombre: registro.nombre.trim(),
        apellido: registro.apellido.trim(),
        carnet: registro.carnet.trim(),
        edad: Number(registro.edad),
        telefono: registro.telefono.trim(),
        departamento: registro.departamento || null,
        clave: registro.clave,
      })
      guardarSesion(data)
      navigate('/paciente/avance')
    } catch (err) {
      setError(err.message)
    } finally {
      setEnviando(false)
    }
  }

  return (
    <div className="auth-pagina">
      <Link to="/" className="volver">
        ← Mob
      </Link>
      <div className="auth-tarjeta">
        <Marca a="/" chica />
        <p className="eyebrow">Paciente</p>
        <h1>Tu perfil y tu avance</h1>
        <p className="ayuda">
          Un solo registro. Después iniciás sesión y ves en qué paso estás:
          cuestionario, hospitales, visita y evaluación.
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
          <form onSubmit={enviarLogin} className="form-auth">
            <label>
              Teléfono o carnet
              <input
                value={login.identificador}
                onChange={(e) =>
                  setLogin({ ...login, identificador: e.target.value })
                }
                required
                autoComplete="username"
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
                autoComplete="current-password"
              />
            </label>
            {error && <p className="error">{error}</p>}
            <button type="submit" disabled={enviando}>
              {enviando ? 'Entrando…' : 'Entrar a mi avance'}
            </button>
          </form>
        ) : (
          <form onSubmit={enviarRegistro} className="form-auth">
            <div className="fila">
              <label>
                Nombre
                <input
                  value={registro.nombre}
                  onChange={(e) =>
                    setRegistro({ ...registro, nombre: e.target.value })
                  }
                  required
                  minLength={2}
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
                  minLength={2}
                />
              </label>
            </div>
            <div className="fila">
              <label>
                Carnet
                <input
                  value={registro.carnet}
                  onChange={(e) =>
                    setRegistro({ ...registro, carnet: e.target.value })
                  }
                  required
                />
              </label>
              <label>
                Edad
                <input
                  type="number"
                  min={0}
                  max={120}
                  value={registro.edad}
                  onChange={(e) =>
                    setRegistro({ ...registro, edad: e.target.value })
                  }
                  required
                />
              </label>
            </div>
            <label>
              Teléfono
              <input
                value={registro.telefono}
                onChange={(e) =>
                  setRegistro({ ...registro, telefono: e.target.value })
                }
                placeholder="71234567"
                required
              />
            </label>
            <label>
              Departamento
              <select
                value={registro.departamento}
                onChange={(e) =>
                  setRegistro({ ...registro, departamento: e.target.value })
                }
              >
                {DEPARTAMENTOS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </label>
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
                Repetir clave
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
              {enviando ? 'Creando perfil…' : 'Crear mi perfil'}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
