import { useEffect, useState } from 'react';
import { getHealth } from './api/client';

type ApiStatus = 'loading' | 'ok' | 'error';

const STATUS_LABEL: Record<ApiStatus, string> = {
  loading: 'Carregando...',
  ok: 'API: ok',
  error: 'API indisponível',
};

const STATUS_CLASS: Record<ApiStatus, string> = {
  loading: 'status-carregando',
  ok: 'status-ok',
  error: 'status-erro',
};

const cabecalho = (
  <header className="cabecalho">
    <img className="logo" src="/logo-schmid.jpg" alt="Schmid" width={56} height={56} />
    <h1 className="titulo">CRM Schmid</h1>
    <p className="subtitulo">Painel interno da corretora</p>
  </header>
);

export function App() {
  const [apiStatus, setApiStatus] = useState<ApiStatus>('loading');

  useEffect(() => {
    let active = true;

    getHealth()
      .then((health) => {
        if (!active) return;
        setApiStatus(health.status === 'ok' ? 'ok' : 'error');
      })
      .catch(() => {
        if (!active) return;
        setApiStatus('error');
      });

    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="pagina">
      <div className="container">
        {cabecalho}

        <section className="card" aria-labelledby="status-api-titulo">
          <h2 id="status-api-titulo" className="card-rotulo">
            Status da integração
          </h2>
          <div
            role="status"
            aria-live="polite"
            className={`status-linha ${STATUS_CLASS[apiStatus]}`}
          >
            <span className="status-ponto" aria-hidden="true" />
            <span>{STATUS_LABEL[apiStatus]}</span>
          </div>
        </section>
      </div>
    </main>
  );
}

export default App;
