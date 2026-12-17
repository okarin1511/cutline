import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import Review from './Review.tsx'
import { conf } from './api'

// Review links are served by the Cutline server itself, so the API is wherever this page came from.
const share = location.pathname.match(/^\/review\/([\w-]+)/)?.[1]
if (share) conf.server = location.origin

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {share
      ? <div className="h-full flex"><Review repo="" rev="" reload={async () => {}} share={share} /></div>
      : <App />}
  </StrictMode>,
)
