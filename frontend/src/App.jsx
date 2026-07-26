import { Navigate, Route, Routes } from 'react-router-dom'
import { leerSesion } from './api'
import Landing from './paginas/Landing'
import PacienteAuth from './paginas/PacienteAuth'
import PacienteAvance from './paginas/PacienteAvance'
import PacienteCuestionario from './paginas/PacienteCuestionario'
import PacienteHospitales from './paginas/PacienteHospitales'
import PacienteCita from './paginas/PacienteCita'
import PacienteVisita from './paginas/PacienteVisita'
import MedicoAuth from './paginas/MedicoAuth'
import MedicoPanel from './paginas/MedicoPanel'
import MedicoEstudio from './paginas/MedicoEstudio'

function Requiere({ rol, children }) {
  const sesion = leerSesion()
  if (!sesion || sesion.rol !== rol) {
    return <Navigate to={rol === 'medico' ? '/medico' : '/paciente'} replace />
  }
  return children
}

export default function App() {
  return (
    <div className="shell">
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/paciente" element={<PacienteAuth />} />
        <Route
          path="/paciente/avance"
          element={
            <Requiere rol="paciente">
              <PacienteAvance />
            </Requiere>
          }
        />
        <Route
          path="/paciente/cuestionario"
          element={
            <Requiere rol="paciente">
              <PacienteCuestionario />
            </Requiere>
          }
        />
        <Route
          path="/paciente/hospitales"
          element={
            <Requiere rol="paciente">
              <PacienteHospitales />
            </Requiere>
          }
        />
        <Route
          path="/paciente/cita"
          element={
            <Requiere rol="paciente">
              <PacienteCita />
            </Requiere>
          }
        />
        <Route
          path="/paciente/visita"
          element={
            <Requiere rol="paciente">
              <PacienteVisita />
            </Requiere>
          }
        />
        <Route path="/medico" element={<MedicoAuth />} />
        <Route
          path="/medico/panel"
          element={
            <Requiere rol="medico">
              <MedicoPanel />
            </Requiere>
          }
        />
        <Route
          path="/medico/paciente/:pacienteId/estudios"
          element={
            <Requiere rol="medico">
              <MedicoEstudio />
            </Requiere>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </div>
  )
}
