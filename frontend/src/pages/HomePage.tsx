import { useEffect, useState } from 'react';
import { getHealth } from '../api/client';
import { isPapelInterno, PAPEL_LABEL } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useResumoAlertas } from '../components/alertas/alertas';
import { AppShell } from '../components/AppShell';
import { Decisoes, type ItemDecisao } from '../components/comum/Decisoes';
import { IconAlert, IconBarChart, IconBriefcase, IconUsers } from '../components/Icons';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { useInativacoesPendentes } from '../hooks/useInativacoesPendentes';
import { useLembreteJustos } from '../hooks/useLembreteJustos';
import { Link } from '../router';
import './HomePage.css';

type ApiStatus = 'loading' | 'ok' | 'error';

const STATUS_LABEL: Record<ApiStatus, string> = {
  loading: 'Verificando o sistema…',
  ok: 'Sistema funcionando',
  error: 'Sistema fora do ar',
};

export function HomePage() {
  useDocumentTitle('Início');

  const { user } = useAuth();
  const [apiStatus, setApiStatus] = useState<ApiStatus>('loading');
  const inativacoesPendentes = useInativacoesPendentes();
  const justosPendentes = useLembreteJustos();
  const alertas = useResumoAlertas(isPapelInterno(user?.papel));

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getHealth(controller.signal)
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
      controller.abort();
    };
  }, []);

  if (!user) {
    return null;
  }

  const avisos: ItemDecisao[] = [];
  if (inativacoesPendentes > 0) {
    avisos.push({
      id: 'inativacoes',
      titulo: `${inativacoesPendentes} ${inativacoesPendentes === 1 ? 'corretora' : 'corretoras'} com situação irregular na Receita para conferir`,
      texto: 'Veja cada uma e decida se ela sai da base ativa.',
      acoes: (
        <Link to="/base-corretores/inativacoes" className="btn btn-primary">
          Conferir
        </Link>
      ),
    });
  }
  if (justosPendentes > 0) {
    avisos.push({
      id: 'justos',
      titulo: 'A produção da Justos ainda não foi publicada nas Metas',
      texto: 'O mês está acabando.',
      acoes: (
        <Link to="/producao/justos" className="btn btn-primary">
          Abrir a Justos
        </Link>
      ),
    });
  }
  if (alertas && alertas.abertos > 0) {
    const { abertos, urgentes } = alertas;
    avisos.push({
      id: 'alertas',
      titulo: `${abertos} ${abertos === 1 ? 'alerta aberto' : 'alertas abertos'}`,
      texto:
        urgentes > 0
          ? `${urgentes} ${urgentes === 1 ? 'é urgente' : 'são urgentes'}.`
          : 'Nenhum deles é urgente.',
      acoes: (
        <Link to="/alertas" className="btn btn-secondary">
          Ver alertas
        </Link>
      ),
    });
  }

  const atalhos = [
    { to: '/corretores', icone: IconBriefcase, nome: 'Carteira de corretores', texto: 'Parceiros, etapas, conversas e cadastro.' },
    { to: '/producao', icone: IconBarChart, nome: 'Produção', texto: 'Vendas e metas por seguradora.' },
    ...(user.papel === 'gestor'
      ? [{ to: '/usuarios', icone: IconUsers, nome: 'Usuários', texto: 'Convites, acessos e papéis da equipe.' }]
      : []),
  ];

  return (
    <AppShell sectionTitle="Início">
      <div className="inicio">
        <header className="inicio-topo">
          <h1>Olá, {user.nome}</h1>
          <p>Schmid Corretora · {PAPEL_LABEL[user.papel]}</p>
        </header>

        {apiStatus === 'error' ? (
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span>Não consegui falar com o sistema. Recarregue a página em alguns minutos.</span>
          </div>
        ) : null}

        <div className={avisos.length > 0 ? 'inicio-colunas' : undefined}>
          {/* Sem item o bloco some: os avisos não distinguem "nada" de "não consegui ler". */}
          {avisos.length > 0 ? (
            <Decisoes
              rotulo="Avisos"
              titulo={avisos.length === 1 ? '1 aviso para você' : `${avisos.length} avisos para você`}
              vazio=""
              itens={avisos}
            />
          ) : null}

          <nav className="inicio-atalhos" aria-labelledby="atalhos-titulo">
            <h2 id="atalhos-titulo">Ir para</h2>
            <ul>
              {atalhos.map((a) => (
                <li key={a.to}>
                  <Link to={a.to}>
                    {a.icone}
                    <span>
                      <strong>{a.nome}</strong>
                      <small>{a.texto}</small>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        </div>

        <p className="inicio-estado" data-estado={apiStatus} role="status">
          <i aria-hidden="true" />
          {STATUS_LABEL[apiStatus]}
        </p>
      </div>
    </AppShell>
  );
}
