import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import { tentarRecarregarAposDeploy } from './utils/lazyPage';
import './styles/tokens.css';
import './styles/global.css';

window.addEventListener('vite:preloadError', (event) => {
  if (tentarRecarregarAposDeploy()) {
    event.preventDefault();
  }
});

const rootElement = document.getElementById('root');

if (!rootElement) {
  throw new Error('Elemento #root não encontrado');
}

createRoot(rootElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
