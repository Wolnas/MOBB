/**
 * Cliente HTTP + sesión local (token Bearer).
 */

const BASE = '/api'

const CLAVE_TOKEN = 'mob_token'
const CLAVE_ROL = 'mob_rol'
const CLAVE_PERFIL = 'mob_perfil'

export function guardarSesion({ token, rol, perfil }) {
  localStorage.setItem(CLAVE_TOKEN, token)
  localStorage.setItem(CLAVE_ROL, rol)
  localStorage.setItem(CLAVE_PERFIL, JSON.stringify(perfil))
}

export function leerSesion() {
  const token = localStorage.getItem(CLAVE_TOKEN)
  const rol = localStorage.getItem(CLAVE_ROL)
  const bruto = localStorage.getItem(CLAVE_PERFIL)
  if (!token || !rol) return null
  try {
    return { token, rol, perfil: bruto ? JSON.parse(bruto) : null }
  } catch {
    return { token, rol, perfil: null }
  }
}

export function cerrarSesion() {
  localStorage.removeItem(CLAVE_TOKEN)
  localStorage.removeItem(CLAVE_ROL)
  localStorage.removeItem(CLAVE_PERFIL)
}

async function pedir(ruta, { method = 'GET', body, auth = false } = {}) {
  const cabeceras = { 'Content-Type': 'application/json' }
  if (auth) {
    const sesion = leerSesion()
    if (!sesion?.token) throw new Error('Tenés que iniciar sesión.')
    cabeceras.Authorization = `Bearer ${sesion.token}`
  }

  let respuesta
  try {
    respuesta = await fetch(`${BASE}${ruta}`, {
      method,
      headers: cabeceras,
      body: body != null ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new Error(
      'No se pudo conectar con el servidor. ¿Está corriendo uvicorn?',
    )
  }

  const cuerpo = await respuesta.json().catch(() => null)
  if (!respuesta.ok) {
    const detalle = cuerpo?.detail
    if (typeof detalle === 'string') throw new Error(detalle)
    if (Array.isArray(detalle)) {
      throw new Error(
        detalle
          .map((e) => {
            const campo = (e.loc || []).filter((x) => x !== 'body').join('.')
            return campo ? `${campo}: ${e.msg}` : e.msg
          })
          .join(' · '),
      )
    }
    throw new Error(`Error ${respuesta.status} del servidor.`)
  }
  return cuerpo
}

export function registrarPaciente(datos) {
  return pedir('/paciente/registro', { method: 'POST', body: datos })
}

export function loginPaciente(datos) {
  return pedir('/paciente/login', { method: 'POST', body: datos })
}

export function avancePaciente() {
  return pedir('/paciente/avance', { auth: true })
}

export function hospitalesNeuro() {
  return pedir('/paciente/hospitales-neuro', { auth: true })
}

export function confirmarVisita(datos) {
  return pedir('/paciente/visita', { method: 'POST', body: datos, auth: true })
}

export function elegirHospital(datos) {
  return pedir('/paciente/cita', { method: 'POST', body: datos, auth: true })
}

export function verCita() {
  return pedir('/paciente/cita', { auth: true })
}

export function confirmarCitaPaciente(citaId) {
  return pedir(`/paciente/cita/${citaId}/confirmar`, {
    method: 'POST',
    auth: true,
  })
}

export function confirmarCitaMedico(citaId) {
  return pedir(`/medico/cita/${citaId}/confirmar`, {
    method: 'POST',
    auth: true,
  })
}

/** Catálogo para el alta de médicos. No requiere sesión. */
export function hospitalesParaRegistro() {
  return pedir('/hospitales/neurocirugia')
}

export function estadoModeloIA() {
  return pedir('/medico/modelo', { auth: true })
}

export function estudiosDePaciente(pacienteId) {
  return pedir(`/medico/paciente/${pacienteId}/estudios`, { auth: true })
}

export function registrarEvaluacion(datos) {
  return pedir('/medico/evaluacion', { method: 'POST', body: datos, auth: true })
}

export function registrarLecturaMedico(estudioId, datos) {
  return pedir(`/medico/estudio/${estudioId}/lectura`, {
    method: 'POST',
    body: datos,
    auth: true,
  })
}

/** Sube el estudio sin recomprimir: va como multipart, no como JSON. */
export async function subirEstudio({
  archivo,
  pacienteId,
  casoId,
  evaluacionId,
  modalidad,
}) {
  const sesion = leerSesion()
  const cuerpo = new FormData()
  cuerpo.append('archivo', archivo)
  cuerpo.append('paciente_id', String(pacienteId))
  cuerpo.append('modalidad', modalidad)
  if (casoId) cuerpo.append('caso_id', String(casoId))
  if (evaluacionId) cuerpo.append('evaluacion_id', String(evaluacionId))

  const respuesta = await fetch(`${BASE}/medico/estudio`, {
    method: 'POST',
    headers: sesion?.token ? { Authorization: `Bearer ${sesion.token}` } : {},
    body: cuerpo,
  })
  const datos = await respuesta.json().catch(() => ({}))
  if (!respuesta.ok) {
    throw new Error(datos.detail || 'No se pudo subir el estudio.')
  }
  return datos
}

/** La imagen exige sesión médica, así que se pide con fetch y se hace blob. */
export async function urlImagenEstudio(estudioId) {
  const sesion = leerSesion()
  const respuesta = await fetch(`${BASE}/medico/estudio/${estudioId}/imagen`, {
    headers: sesion?.token ? { Authorization: `Bearer ${sesion.token}` } : {},
  })
  if (!respuesta.ok) throw new Error('No se pudo cargar la imagen.')
  return URL.createObjectURL(await respuesta.blob())
}

export function enviarTriage(datos) {
  return pedir('/triage', { method: 'POST', body: datos })
}

export function registrarMedico(datos) {
  return pedir('/medico/registro', { method: 'POST', body: datos })
}

export function loginMedico(datos) {
  return pedir('/medico/login', { method: 'POST', body: datos })
}

export function panelMedico() {
  return pedir('/medico/panel', { auth: true })
}

export function asignarCaso(casoId) {
  return pedir(`/medico/asignar/${casoId}`, { method: 'POST', auth: true })
}

/** @deprecated legado — preferí registrarPaciente con clave */
export function registrarPacienteLegado(datos) {
  return pedir('/registro', { method: 'POST', body: datos })
}
