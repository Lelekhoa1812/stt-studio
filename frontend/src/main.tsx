import React from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { watchForLockedEngine } from './lib/authGate'
import './styles.css'

watchForLockedEngine()
createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>)
