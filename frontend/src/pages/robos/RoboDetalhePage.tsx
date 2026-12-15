import { useCallback, useEffect, useState } from 'react';
import { podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconArrowLeft } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarDataHora } from '../../utils/documentos';
import {
  lerPrintRodada,
  useMotivos,
  useRobos,
  useRodadas,
  type Motivos,
  type Rodada,
} from './api';
import {
  ESTADO,
  formatarDuracao,
  haQuanto,
  HORA,
  nomeDoRobo,
  resolverMotivo,
  RESULTADO_RODADA,
  textoDiasSemFalha,
} from './robosUtils';
import './robos.css';

function formatarValorDetalhe(valor: unknown): string {
  if (valor === null || valor === undefined) return '—';
  if (typeof valor === 'string' || typeof valor === 'number' || typeof valor === 'boolean') {
    return String(valor);
  }
  return JSON.stringify(valor);
}

function GaleriaPrints({
  robo,
  rodadaId,
  total,
  compacto = false,
}: {
  robo: string;
  rodadaId: string;
  total: number;
  compacto?: boolean;
}) {
  const [urls, setUrls] = useState<(string | null | undefined)[]>([]);
  const [aberto, setAberto] = useState<number | null>(null);

  useEffect(() => {
    if (total <= 0) return;
    const controller = new AbortController();
    const criadas: string[] = [];
    Array.from({ length: total }, (_, i) =>
      lerPrintRodada(robo, rodadaId, i + 1, controller.signal)
        .then((blob) => {
          if (controller.signal.aborted) return null;
          const url = URL.createObjectURL(blob);
          criadas.push(url);
          return url;
        })
        .catch(() => null)
        .then((url) => {
          if (controller.signal.aborted) return;
          setUrls((atual) => {
            const novo = [...atual];
            novo[i] = url;
            return novo;
          });
        }),
    );
    return () => {
      controller.abort();
      criadas.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [robo, rodadaId, total]);

  const mover = useCallback(
    (delta: -1 | 1) => {
      setAberto((atual) => {
        if (atual === null || total <= 1) return atual;
        for (let passo = 1; passo <= total; passo += 1) {
          const candidato = (atual + delta * passo + total) % total;
          if (urls[candidato]) return candidato;
        }
        return atual;
      });
    },
    [total, urls],
  );

  useEffect(() => {
    if (aberto === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'ArrowRight') {
        event.preventDefault();
        mover(1);
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        mover(-1);
      } else if (event.key === 'Escape') {
        event.preventDefault();
        setAberto(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [aberto, mover]);

  if (total <= 0) return null;

  const urlAberta = aberto === null ? null : urls[aberto];
  const disponiveis = urls.filter((u): u is string => Boolean(u)).length;

  return (
    <div className={compacto ? 'robo-galeria-compacta' : 'robo-galeria'}>
      <p className="cad-sub">
        {total === 1 ? '1 print da rodada (clique para ampliar)' : `${total} prints da rodada (clique para ampliar)`}
      </p>
      <ul className={compacto ? 'robo-prints-mini' : 'robo-prints-destaque'} aria-label="Prints da rodada">
        {Array.from({ length: total }, (_, i) => {
          const url = urls[i];
          return (
            <li key={i}>
              {url ? (
                <button
                  type="button"
                  className={compacto ? 'robo-print-card robo-print-card-mini' : 'robo-print-card'}
                  onClick={() => setAberto(i)}
                  aria-label={`Ampliar print ${i + 1} de ${total}`}
                >
                  <img src={url} alt={`Print ${i + 1} da rodada`} />
                  <span>Print {i + 1}</span>
                </button>
              ) : (
                <div
                  className="robo-print-estado"
                  role={url === null ? 'alert' : 'status'}
                >
                  <span>Print {i + 1}: </span>
                  <span>{url === null ? 'print indisponível' : 'carregando…'}</span>
                </div>
              )}
            </li>
          );
        })}
      </ul>

      <ModalDialog
        open={aberto !== null && Boolean(urlAberta)}
        title={aberto === null ? '' : `Print ${aberto + 1} de ${total}`}
        description={total > 1 ? 'Use as setas do teclado ou os botões abaixo para navegar; Esc fecha.' : undefined}
        size="wide"
        onClose={() => setAberto(null)}
        footer={
          total > 1 ? (
            <div className="robo-lightbox-nav">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={disponiveis <= 1}
                onClick={() => mover(-1)}
              >
                Anterior
              </button>
              <span className="cad-sub">
                {(aberto ?? 0) + 1} / {total}
              </span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={disponiveis <= 1}
                onClick={() => mover(1)}
              >
                Próximo
              </button>
            </div>
          ) : undefined
        }
      >
        {aberto !== null && urlAberta ? (
          <img className="robo-print-grande" src={urlAberta} alt={`Print ${aberto + 1} ampliado`} />
        ) : null}
      </ModalDialog>
    </div>
  );
}

function RodadaDestaque({ rodada, motivos }: { rodada: Rodada; motivos: Motivos }) {
  const resultado = RESULTADO_RODADA[rodada.resultado];
  const motivo = resolverMotivo(rodada, motivos);
  const detalhes = Object.entries(rodada.detalhe ?? {});

  return (
    <section
      className={`surface-card robo-destaque robo-destaque-${rodada.resultado}`}
      aria-labelledby="ultima-rodada-titulo"
    >
      <div className="robo-destaque-topo">
        <div className="robo-destaque-titulo-wrap">
          <h2 id="ultima-rodada-titulo" className="robo-secao-titulo">
            Última rodada
          </h2>
          <span className={resultado.badgeCls}>{resultado.label}</span>
        </div>
        <div className="robo-destaque-meta">
          <span>Terminada em {formatarDataHora(rodada.terminada_em)}</span>
          <span>({haQuanto(rodada.terminada_em)})</span>
          <span>· Duração: {formatarDuracao(rodada.duracao_s)}</span>
        </div>
      </div>

      <p className="robo-rodada-resumo">{rodada.resumo}</p>

      {detalhes.length > 0 ? (
        <dl className="robo-detalhe-kv">
          {detalhes.map(([chave, valor]) => (
            <div key={chave} className="robo-detalhe-chip">
              <dt>{chave}</dt>
              <dd>{formatarValorDetalhe(valor)}</dd>
            </div>
          ))}
        </dl>
      ) : null}

      {motivo ? (
        <div className="robo-motivo-grid" aria-label="Diagnóstico da rodada">
          <section className="robo-motivo-card">
            <h3>O que aconteceu</h3>
            <p>{motivo.titulo}</p>
            {rodada.motivo ? <span className="mono robo-motivo-codigo">{rodada.motivo}</span> : null}
          </section>
          <section className="robo-motivo-card">
            <h3>Por quê</h3>
            <p>{motivo.explicacao}</p>
          </section>
          <section className="robo-motivo-card">
            <h3>O que fazer</h3>
            <p>{motivo.acao}</p>
          </section>
        </div>
      ) : null}

      <GaleriaPrints
        key={`${rodada.id}-${rodada.prints}`}
        robo={rodada.robo}
        rodadaId={rodada.id}
        total={rodada.prints}
      />
    </section>
  );
}

function RodadaAnteriorItem({ rodada, motivos }: { rodada: Rodada; motivos: Motivos }) {
  const resultado = RESULTADO_RODADA[rodada.resultado];
  const motivo = resolverMotivo(rodada, motivos);

  return (
    <li className="robo-timeline-item">
      <span className={`robo-dot robo-dot-${rodada.resultado} robo-timeline-ponto`} aria-hidden="true" />
      <article className="surface-card robo-timeline-card">
        <div className="robo-timeline-topo">
          <span className={resultado.badgeCls}>{resultado.label}</span>
          <span className="cad-sub">
            {formatarDataHora(rodada.terminada_em)} · {haQuanto(rodada.terminada_em)} · Duração:{' '}
            {formatarDuracao(rodada.duracao_s)}
          </span>
        </div>
        <p className="robo-timeline-resumo">{rodada.resumo}</p>
        {motivo ? (
          <p className="cad-sub robo-timeline-motivo">
            <strong>{motivo.titulo}</strong>
            {rodada.motivo ? (
              <>
                {' '}
                (<span className="mono">{rodada.motivo}</span>)
              </>
            ) : null}
            : {motivo.explicacao} — {motivo.acao}
          </p>
        ) : null}
        <GaleriaPrints
          key={`${rodada.id}-${rodada.prints}`}
          robo={rodada.robo}
          rodadaId={rodada.id}
          total={rodada.prints}
          compacto
        />
      </article>
    </li>
  );
}

function RoboDetalheConteudo({ robo }: { robo: string }) {
  const nome = nomeDoRobo(robo);
  useDocumentTitle(`${nome} — Saúde dos robôs`);

  const { clearSession } = useAuth();
  const { navigate } = useRouter();
  const [recarga, setRecarga] = useState(0);
  const motivos = useMotivos();

  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const { rodadas, carregando, erro, naoEncontrado } = useRodadas(robo, {
    onUnauthorized,
    recarga,
  });
  const { cartoes } = useRobos(onUnauthorized, recarga);
  const cartao = cartoes?.find((c) => c.robo === robo) ?? null;
  const estado = cartao ? ESTADO[cartao.estado] : null;

  return (
    <AppShell sectionTitle={nome} wide>
      <Link to="/robos" className="back-link">
        {IconArrowLeft}
        <span>Saúde dos robôs</span>
      </Link>

      <div className="page-header robo-detalhe-header">
        <div>
          <div className="robo-detalhe-titulo-linha">
            <h1 className="page-title">{nome}</h1>
            {estado && cartao ? (
              <span className={estado.cls}>
                <span className={`robo-pulso robo-pulso-${cartao.estado}`} aria-hidden="true" />
                {estado.label}
              </span>
            ) : null}
            {cartao?.dias_sem_falha !== undefined && cartao.dias_sem_falha !== null ? (
              <span
                className={`robo-selo-dias${
                  cartao.dias_sem_falha >= 7
                    ? ' robo-selo-ouro'
                    : cartao.dias_sem_falha === 0
                      ? ' robo-selo-zero'
                      : ''
                }`}
              >
                {textoDiasSemFalha(cartao.dias_sem_falha)}
              </span>
            ) : null}
          </div>
          {cartao ? (
            <dl className="robo-detalhe-status-meta">
              <div>
                <dt>Último batimento</dt>
                <dd>{cartao.ultimo_batimento ? `às ${HORA.format(new Date(cartao.ultimo_batimento))}` : '—'}</dd>
              </div>
              <div>
                <dt>Última execução</dt>
                <dd>{cartao.ultima_execucao ? haQuanto(cartao.ultima_execucao) : '—'}</dd>
              </div>
              <div>
                <dt>Próxima execução</dt>
                <dd>{cartao.proxima_execucao ? `às ${HORA.format(new Date(cartao.proxima_execucao))}` : '—'}</dd>
              </div>
              {cartao.robo !== 'backup' ? (
                <div>
                  <dt>Sucesso em 7 dias</dt>
                  <dd>{cartao.taxa_7d === null ? '—' : `${Math.round(cartao.taxa_7d)} %`}</dd>
                </div>
              ) : null}
            </dl>
          ) : null}
        </div>
      </div>

      {naoEncontrado ? (
        <section className="surface-card">
          <h2 className="robo-secao-titulo">Robô não encontrado</h2>
          <p className="cad-sub">O robô solicitado não existe ou não está disponível.</p>
          <div className="robo-card-acoes">
            <Link to="/robos" className="btn btn-secondary btn-sm">
              Voltar para Saúde dos robôs
            </Link>
          </div>
        </section>
      ) : erro ? (
        <div className="alert alert-error" role="alert">
          Não foi possível carregar as rodadas.{' '}
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setRecarga((n) => n + 1)}>
            Tentar de novo
          </button>
        </div>
      ) : carregando ? (
        <div className="skeleton-stack" role="status" aria-label="Carregando histórico do robô">
          <div className="skeleton-block" style={{ height: 220 }} />
          <div className="skeleton-block" style={{ height: 96 }} />
          <div className="skeleton-block" style={{ height: 96 }} />
        </div>
      ) : !rodadas || rodadas.length === 0 ? (
        <section className="surface-card empty-state" role="status">
          <p className="empty-title">Ainda sem rodadas registradas</p>
          <p className="empty-desc">
            Quando este robô processar pedidos, coletar dados ou registrar uma falha, as últimas 3 rodadas aparecerão aqui.
          </p>
        </section>
      ) : (
        <>
          <RodadaDestaque rodada={rodadas[0]!} motivos={motivos} />

          {rodadas.length > 1 ? (
            <section className="robo-anteriores" aria-labelledby="rodadas-anteriores-titulo">
              <h2 id="rodadas-anteriores-titulo" className="robo-secao-titulo">
                Rodadas anteriores
              </h2>
              <ol className="robo-timeline">
                {rodadas.slice(1, 3).map((r) => (
                  <RodadaAnteriorItem key={r.id} rodada={r} motivos={motivos} />
                ))}
              </ol>
            </section>
          ) : null}
        </>
      )}
    </AppShell>
  );
}

export function RoboDetalhePage({ robo }: { robo: string }) {
  useDocumentTitle('Robô — Saúde dos robôs');
  const { user } = useAuth();
  if (!podeGerirCarteira(user?.papel)) {
    return (
      <AppShell sectionTitle="Acesso restrito">
        <section className="surface-card">
          <h1 className="page-title">Acesso restrito</h1>
          <p className="surface-card-desc">403 — Esta área é exclusiva para gestor e administrativo.</p>
          <Link to="/" className="btn btn-secondary">
            Voltar ao início
          </Link>
        </section>
      </AppShell>
    );
  }
  return <RoboDetalheConteudo robo={robo} />;
}
