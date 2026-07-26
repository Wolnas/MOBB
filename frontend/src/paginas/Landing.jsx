import { Link } from 'react-router-dom'

const BOT_URL =
  (import.meta.env.VITE_TELEGRAM_BOT_URL || '').trim() ||
  'https://t.me/Mobb29_bot'

export default function Landing() {
  return (
    <div className="landing">
      <div className="landing-fondo" aria-hidden="true" />
      <header className="landing-hero">
        <div className="landing-texto">
          <p className="marca">Mob</p>
          <h1>Orientación clínica que acompaña hasta la evaluación</h1>
          <p className="lead">
            El paciente construye su perfil y ve su avance. El médico entra
            cuando la visita está verificada — sin diagnósticos automáticos,
            con un recorrido claro.
          </p>
          <div className="landing-acciones">
            <Link className="btn primario" to="/paciente">
              Soy paciente
            </Link>
            <Link className="btn fantasma" to="/medico">
              Soy médico
            </Link>
          </div>
          <a
            className="link-bot"
            href={BOT_URL}
            target="_blank"
            rel="noopener noreferrer"
          >
            También podés seguir por Telegram → Mobb29_bot
          </a>
        </div>
        <video
          className="landing-marca-video"
          src="/marca-mob.mp4"
          poster="/logo-mob.png"
          autoPlay
          muted
          loop
          playsInline
          aria-label="Marca Mob"
        />
      </header>

      <section className="landing-pasos">
        <article>
          <span>01</span>
          <h2>Perfil y cuestionario</h2>
          <p>Registro único, avance visible, orientación SNNOOP10.</p>
        </article>
        <article>
          <span>02</span>
          <h2>Neurocirugía cercana</h2>
          <p>Hospitales con neurocirugía; confirmás la visita con un código.</p>
        </article>
        <article>
          <span>03</span>
          <h2>Evaluación médica</h2>
          <p>
            El médico toma el caso; el estudio y la red neuronal ordenan la
            prioridad.
          </p>
        </article>
      </section>

      <footer className="landing-pie">
        Mob prioriza derivación. No diagnostica ni reemplaza a un profesional.
      </footer>
    </div>
  )
}
