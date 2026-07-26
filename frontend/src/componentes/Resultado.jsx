/**
 * Pantalla final: la recomendación para el paciente.
 *
 * ⚠️  REGLA CENTRAL DEL PROYECTO
 *     Este componente muestra ÚNICAMENTE `mensaje_enviado`, el texto que
 *     compuso el backend en `mob/notificaciones.py`. Nunca `nivel_riesgo`,
 *     `n_red_flags` ni las banderas SNNOOP10: son información interna del
 *     equipo médico y del dashboard.
 *
 *     El backend ya verifica que ese texto no contenga terminología de
 *     clasificación (`_verificar_vocabulario`). Acá no se le agrega ninguna
 *     etiqueta, color de alarma ni ícono que reintroduzca por diseño lo que se
 *     quitó del texto.
 *
 *     El sistema orienta la derivación. NO diagnostica.
 */
export default function Resultado({ resultado, alReiniciar }) {
  const mensaje = resultado?.mensaje_enviado

  return (
    <section className="tarjeta">
      <h2>Tu orientación</h2>

      {mensaje ? (
        // El backend devuelve el texto con saltos de línea y viñetas; se
        // respeta tal cual con white-space: pre-wrap (ver estilos.css).
        <div className="mensaje">{mensaje}</div>
      ) : (
        // Sin teléfono registrado no se compone un envío. Se dice con
        // honestidad en vez de mostrar una pantalla vacía.
        <div className="mensaje">
          <p>
            Registramos tus respuestas. Como no dejaste un teléfono, no podemos
            enviarte la recomendación por mensaje.
          </p>
          <p>
            Si el dolor persiste o cambia, te recomendamos consultar con un
            profesional de la salud.
          </p>
        </div>
      )}

      {resultado?.notificado && (
        <p className="ayuda">También te lo enviamos por mensaje.</p>
      )}

      <button className="secundario" onClick={alReiniciar}>
        Registrar otra persona
      </button>
    </section>
  )
}
