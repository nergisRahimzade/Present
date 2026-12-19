import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import './index.css'
import { Intro } from './intro/Intro'
import { InputPage } from './pages/InputPage'
import { ResultsPage } from './pages/ResultsPage'
import { NotFound } from './components/Shell'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <Intro />
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<InputPage />} />
        <Route path="/jobs/:id" element={<ResultsPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
)
