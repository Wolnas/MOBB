import { Link } from 'react-router-dom'

/** Logo + nombre. En paneles enlaza al inicio del rol. */
export default function Marca({ a = '/', chica = false }) {
  return (
    <Link to={a} className={`marca-inline${chica ? ' chica' : ''}`}>
      <img src="/logo-mob-alfa.png" alt="" width={chica ? 36 : 44} height={chica ? 36 : 44} />
      <span>Mob</span>
    </Link>
  )
}
