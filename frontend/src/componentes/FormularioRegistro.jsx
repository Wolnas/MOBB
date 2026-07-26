import { useState } from 'react'
import { registrarPaciente } from '../api'

/**
 * Formulario de registro de paciente.
 *
 * Obligatorios: nombre, apellido, carnet, edad y TELÉFONO.
 *
 * El teléfono es obligatorio porque es la CLAVE DE ASOCIACIÓN ENTRE CANALES:
 * la misma persona que se registra acá y después escribe por Telegram se
 * reconoce por su número, no por el chat desde el que escriba.
 *
 * `departamento` sigue siendo opcional (sirve para mostrar hospitales de su
 * zona cuando el dataset esté cargado).
 *
 * ⚠️  El carnet es un dato personal sensible: no se guarda en localStorage ni
 *     se muestra en pantallas posteriores.
 */

/**
 * Valida un teléfono boliviano del lado del cliente.
 *
 * Réplica de `mob.validaciones.normalizar_telefono`: +591 seguido de 8
 * dígitos, u 8 dígitos solos, tolerando espacios, guiones y paréntesis.
 *
 * Es sólo para dar retorno inmediato al usuario — el backend valida igual y es
 * la autoridad. Una validación de cliente nunca sustituye a la del servidor.
 *
 * @param {string} valor
 * @returns {string|null} El número normalizado, o null si es inválido.
 */
export function normalizarTelefonoBoliviano(valor) {
  const limpio = (valor || '').replace(/[\s\-().]/g, '')
  const coincidencia = /^(?:\+?591)?(\d{8})$/.exec(limpio)
  return coincidencia ? `+591${coincidencia[1]}` : null
}
export default function FormularioRegistro({ alRegistrar }) {
  const [campos, setCampos] = useState({
    nombre: '',
    apellido: '',
    carnet: '',
    edad: '',
    telefono: '',
    departamento: '',
  })
  const [error, setError] = useState(null)
  const [errorTelefono, setErrorTelefono] = useState(null)
  const [enviando, setEnviando] = useState(false)

  const telefonoNormalizado = normalizarTelefonoBoliviano(campos.telefono)
  const telefonoOk = telefonoNormalizado !== null

  function cambiar(evento) {
    const { name, value } = evento.target
    setCampos((previos) => ({ ...previos, [name]: value }))
    if (name === 'telefono') setErrorTelefono(null)
  }

  async function enviar(evento) {
    evento.preventDefault()
    setError(null)

    // El teléfono se valida antes de enviar: sin él no hay clave de asociación
    // entre el formulario web y Telegram, así que no se avanza.
    if (!telefonoOk) {
      setErrorTelefono(
        campos.telefono.trim()
          ? 'Número inválido. Usá 8 dígitos, o +591 y 8 dígitos.'
          : 'El teléfono es obligatorio.',
      )
      return
    }

    setEnviando(true)
    try {
      const paciente = await registrarPaciente({
        nombre: campos.nombre.trim(),
        apellido: campos.apellido.trim(),
        carnet: campos.carnet.trim(),
        edad: Number(campos.edad),
        telefono: telefonoNormalizado,
        // Opcional: se omite si está vacío, el backend lo acepta null.
        departamento: campos.departamento.trim() || null,
      })
      alRegistrar(paciente)
    } catch (e) {
      setError(e.message)
    } finally {
      setEnviando(false)
    }
  }

  return (
    <form className="tarjeta" onSubmit={enviar} noValidate>
      <h2>Registro</h2>
      <p className="ayuda">
        Necesitamos estos datos para asociar tus respuestas y poder darte una
        orientación.
      </p>

      <div className="fila">
        <label className="campo">
          <span>Nombre</span>
          <input
            name="nombre"
            value={campos.nombre}
            onChange={cambiar}
            autoComplete="given-name"
            required
            minLength={2}
          />
        </label>

        <label className="campo">
          <span>Apellido</span>
          <input
            name="apellido"
            value={campos.apellido}
            onChange={cambiar}
            autoComplete="family-name"
            required
            minLength={2}
          />
        </label>
      </div>

      <div className="fila">
        <label className="campo">
          <span>Carnet de identidad</span>
          <input
            name="carnet"
            value={campos.carnet}
            onChange={cambiar}
            placeholder="1234567 SC"
            required
          />
        </label>

        <label className="campo">
          <span>Edad</span>
          <input
            name="edad"
            type="number"
            value={campos.edad}
            onChange={cambiar}
            min={0}
            max={120}
            required
          />
        </label>
      </div>

      <label className="campo">
        <span>Teléfono</span>
        <input
          name="telefono"
          value={campos.telefono}
          onChange={cambiar}
          onBlur={() =>
            setErrorTelefono(
              campos.telefono.trim() && !telefonoOk
                ? 'Número inválido. Usá 8 dígitos, o +591 y 8 dígitos.'
                : null,
            )
          }
          placeholder="71234567 o +59171234567"
          inputMode="tel"
          required
          aria-invalid={errorTelefono ? 'true' : undefined}
          aria-describedby="ayuda-telefono"
        />
        <small id="ayuda-telefono">
          Lo usamos para enviarte la recomendación y para reconocerte si
          después nos escribís por Telegram.
        </small>
        {errorTelefono && (
          <small className="error-campo" role="alert">
            {errorTelefono}
          </small>
        )}
      </label>

      <details className="opcionales">
        <summary>Dato opcional</summary>
        <label className="campo">
          <span>Departamento</span>
          <input
            name="departamento"
            value={campos.departamento}
            onChange={cambiar}
            placeholder="Santa Cruz"
          />
          <small>Nos permite mostrarte opciones de atención en tu zona.</small>
        </label>
      </details>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      <button type="submit" disabled={enviando || !telefonoOk}>
        {enviando ? 'Registrando…' : 'Continuar'}
      </button>
    </form>
  )
}
