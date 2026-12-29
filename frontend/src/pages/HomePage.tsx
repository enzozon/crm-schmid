import { useEffect, useState } from 'react';
import { getHealth } from '../api/client';
import { isPapelInterno, PAPEL_LABEL } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useResumoAlertas } from '../components/alertas/alertas';
import { AppShell } from '../components/AppShell';
import { Decisoes, type ItemDecisao } from '../components/comum/Decisoes';
import { IconAlert } from '../components/Icons';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { useInativacoesPendentes } from '../hooks/useInativacoesPendentes';
import { useLembreteJustos } from '../hooks/useLembreteJustos';
import { Link } from '../router';
import './HomePage.css';
import { ProducaoEmpresa, ProducaoMinha } from './InicioProducao';
import {
  descreverTiposAlerta,
  PainelOperacional,
  useResumoAlertasDetalhado,
} from './InicioResumo';

function desativarAnuncioDoTitulo(bloco: HTMLDivElement | null) {
  // O status persistente do Início já anuncia a quantidade.
  bloco?.querySelector('.peca-decisoes-topo')?.removeAttribute('aria-live');
}

export function HomePage() {
  useDocumentTitle('Início');

  const { user } = useAuth();
  const [foraDoAr, setForaDoAr] = useState(false);
  const inativacoesPendentes = useInativacoesPendentes();
  const justosPendentes = useLembreteJustos();
  const ehComercial = user?.papel === 'comercial';
  const alertasComercial = useResumoAlertas(ehComercial);
  const alertasInterno = useResumoAlertasDetalhado(isPapelInterno(user?.papel) && !ehComercial);
  const alertas = ehComercial ? alertasComercial : alertasInterno;

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getHealth(controller.signal)
      .then((health) => {
        if (!active) return;
        setForaDoAr(health.status !== 'ok');
      })
      .catch(() => {
        if (!active) return;
        setForaDoAr(true);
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
    const detalheTipos = !ehComercial && alertasInterno ? descreverTiposAlerta(alertasInterno.porTipo) : null;
    const textoUrgencia =
      urgentes > 0
        ? `${urgentes} ${urgentes === 1 ? 'é urgente' : 'são urgentes'}.`
        : 'Nenhum deles é urgente.';
    avisos.push({
      id: 'alertas',
      titulo: `${abertos} ${abertos === 1 ? 'alerta aberto' : 'alertas abertos'}`,
      texto: detalheTipos ? `${textoUrgencia} ${detalheTipos}` : textoUrgencia,
      acoes: (
        <Link to="/alertas" className="btn btn-secondary">
          Ver alertas
        </Link>
      ),
    });
  }

  const tituloAvisos = avisos.length === 1 ? '1 aviso para você' : `${avisos.length} avisos para você`;

  return (
    <AppShell sectionTitle="Início">
      <div className="inicio">
        <header className="inicio-topo">
          <h1>Olá, {user.nome}</h1>
          <p>Schmid Corretora · {PAPEL_LABEL[user.papel]}</p>
        </header>

        {foraDoAr ? (
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span>Não consegui falar com o sistema. Recarregue a página em alguns minutos.</span>
          </div>
        ) : null}

        {user.papel === 'comercial' ? (
          <ProducaoMinha />
        ) : (
          <>
            <ProducaoEmpresa />
            {user.papel === 'gestor' || user.papel === 'administrativo' ? (
              <PainelOperacional papel={user.papel} />
            ) : null}
          </>
        )}

        <div className="sr-only" role="status" aria-label="Quantidade de avisos">
          {avisos.length > 0 ? tituloAvisos : ''}
        </div>
        {/* Sem item o bloco some: os avisos não distinguem "nada" de "não consegui ler". */}
        {avisos.length > 0 ? (
          <div ref={desativarAnuncioDoTitulo}>
            <Decisoes rotulo="Avisos" titulo={tituloAvisos} vazio="" itens={avisos} />
          </div>
        ) : null}
      </div>
    </AppShell>
  );
}
