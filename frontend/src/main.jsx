import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App.jsx';

import './styles/global.css';
import './styles/three-d.css';
import './styles/navbar.css';
import './styles/home.css';
import './styles/dashboard.css';
import './styles/transcription.css';
import './styles/multilingual.css';
import './styles/consultations.css';
import './styles/responsive.css';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>
);
