/**
 * Pantalla de entrada: dos caminos para empezar.
 *
 * 1. Registrarse en la web → formulario + cuestionario en esta app.
 * 2. Registrarse mediante el bot de Telegram → seguimiento por chat
 *    (el bot pide teléfono, registra y hace el triage por el mismo motor).
 *
 * El enlace del bot viene de VITE_TELEGRAM_BOT_URL o, por defecto,
 * https://t.me/Mobb29_bot. El token de BotFather NUNCA va acá.
 */

const BOT_URL_DEFAULT = 'https://t.me/Mobb29_bot'

function urlDelBot() {
  const desdeEnv = (import.meta.env.VITE_TELEGRAM_BOT_URL || '').trim()
  return desdeEnv || BOT_URL_DEFAULT
}

export default function PantallaInicio({ alElegirWeb }) {
  const botUrl = urlDelBot()

  return (
    <section className="tarjeta">
      <h2>¿Cómo querés empezar?</h2>
      <p className="ayuda">
        Podés registrarte acá en la web, o abrir el bot de Telegram para que te
        haga el seguimiento por mensaje. En los dos caminos usamos el mismo
        cuestionario.
      </p>

      <div className="opciones-inicio">
        <button type="button" onClick={alElegirWeb}>
          Registrarme aquí
        </button>

        <a
          className="boton-enlace secundario"
          href={botUrl}
          target="_blank"
          rel="noopener noreferrer"
        >
          Registrarme mediante el bot
        </a>
      </div>

      <p className="ayuda">
        El bot es <strong>Mobb29_bot</strong>. Al abrirlo, te pedirá el teléfono
        primero para reconocerte si ya te registraste por la web.
      </p>
    </section>
  )
}
