import { useCallback, useEffect, useMemo, useState } from 'react';
import { podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconArrowLeft } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import {
  lerPrintRodada,
  lerVisao,
  REFETCH_DISPARO_MS,
  REFETCH_ROBOS_MS,
  SEGURADORAS,
  useCatalogo,
  useConsulta,
  useMotivos,
  type Catalogo,
  type ItemFila,
  type Motivos,
  type NomeRobo,
  type Rodada,
  type Visao,
} from './api';
import { ChipFila, ChipResultado, ChipSituacao, Icone, rotuloSituacao } from './Chips';
import { detalheSituacao, emAndamento, motivoIndisponivel, situacaoDe, useDisparo } from './disparo';
import { AcessoRestrito } from './RobosPage';
import {
  contar,
  ehRobo,
  falhaPreparo,
  formatarDuracao,
  fraseRodada,
  FUNCAO,
  haQuanto,
  motivoFila,
  NOME,
  proximaVez,
  quando,
  resolverMotivo,
  formatarVersaoRobo,
} from './robosUtils';
import './robos.css';

function GaleriaPrints({
  robo,
  rodadaId,
  total,
}: {
  robo: string;
  rodadaId: string;
  total: number;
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
    <div className="robo-galeria">
      <ul className="robo-prints" aria-label="Prints da rodada">
        {Array.from({ length: total }, (_, i) => {
          const url = urls[i];
          return (
            <li key={i}>
              {url ? (
                <button
                  type="button"
                  className="robo-print-card"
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
                  <span>{url === null ? 'indisponível' : 'carregando…'}</span>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <p className="robo-sub">{contar(total, 'print', 'prints')} da rodada. Clique para ampliar.</p>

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
                className="btn btn-secondary"
                disabled={disponiveis <= 1}
                onClick={() => mover(-1)}
              >
                Anterior
              </button>
              <span className="robo-sub">
                {(aberto ?? 0) + 1} / {total}
              </span>
              <button
                type="button"
                className="btn btn-secondary"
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

function CorpoRodada({
  rodada,
  motivos,
  noHistorico = false,
  onTentarDeNovo,
}: {
  rodada: Rodada;
  motivos: Motivos;
  /** No histórico, a linha clicada já traz a frase, o horário e a duração. */
  noHistorico?: boolean;
  /** Só na última rodada, quando o robô espera alguém resolver algo. */
  onTentarDeNovo?: () => void;
}) {
  const motivo = resolverMotivo(rodada, motivos);
  return (
    <div className={rodada.prints > 0 ? 'robo-rodada robo-rodada-com-print' : 'robo-rodada'}>
      <div className="robo-rodada-texto">
        {noHistorico ? (
          motivo ? null : <p className="robo-sub">Nenhum problema nesta rodada.</p>
        ) : (
          <>
            <p className="robo-rodada-frase">{fraseRodada(rodada)}</p>
            <p className="robo-sub">
              Terminou {quando(rodada.terminada_em).toLowerCase()} ({haQuanto(rodada.terminada_em)}) · Duração:{' '}
              {formatarDuracao(rodada.duracao_s)}
            </p>
          </>
        )}
        {motivo ? (
          <dl className="robo-diagnostico">
            <div>
              <dt>O que aconteceu</dt>
              <dd>{motivo.titulo}</dd>
            </div>
            <div>
              <dt>Por quê</dt>
              <dd>{motivo.explicacao}</dd>
            </div>
            <div>
              <dt>O que fazer</dt>
              <dd>
                {motivo.acao}
                {onTentarDeNovo ? (
                  <button type="button" className="btn btn-primary" onClick={onTentarDeNovo}>
                    Já resolvi, disparar agora
                  </button>
                ) : null}
              </dd>
            </div>
          </dl>
        ) : null}
      </div>
      <GaleriaPrints
        key={`${rodada.id}-${rodada.prints}`}
        robo={rodada.robo}
        rodadaId={rodada.id}
        total={rodada.prints}
      />
    </div>
  );
}

function ItemHistorico({ rodada, motivos }: { rodada: Rodada; motivos: Motivos }) {
  // os prints só são buscados quando a pessoa abre a rodada
  const [aberto, setAberto] = useState(false);
  return (
    <li>
      <details className="robo-historico-item" onToggle={(e) => setAberto(e.currentTarget.open)}>
        <summary>
          <ChipResultado resultado={rodada.resultado} />
          <span className="robo-historico-meio">
            <strong>
              {quando(rodada.terminada_em)} · Duração: {formatarDuracao(rodada.duracao_s)}
            </strong>
            <span className="robo-sub">{fraseRodada(rodada)}</span>
          </span>
          <span className="robo-historico-abrir">
            Detalhes <Icone forma="seta" tamanho={18} />
          </span>
        </summary>
        {aberto ? <CorpoRodada rodada={rodada} motivos={motivos} noHistorico /> : null}
      </details>
    </li>
  );
}

function porQue(item: ItemFila, robo: NomeRobo, catalogo: Catalogo): string {
  if (item.motivo) return ` · Motivo: ${motivoFila(item.motivo, robo, catalogo)}`;
  const falha = falhaPreparo(item, robo, catalogo);
  return falha ? ` · Última tentativa: ${falha}` : '';
}

function PedidosDoRobo({
  robo,
  fila,
  catalogo,
  onTentar,
}: {
  robo: NomeRobo;
  fila: ItemFila[] | null;
  catalogo: Catalogo;
  onTentar: () => void;
}) {
  const rotina = !SEGURADORAS.includes(robo);
  const esperando = fila?.filter((i) => i.situacao === 'esperando').length ?? 0;
  return (
    <section className="robo-bloco" aria-labelledby="pedidos-titulo">
      <div>
        <h2 id="pedidos-titulo" className="robo-titulo">
          Pedidos deste robô
        </h2>
        {!rotina && fila && fila.length > 0 ? (
          <p className="robo-sub">{contar(esperando, 'pedido espera', 'pedidos esperam')} disparo</p>
        ) : null}
      </div>
      {rotina ? (
        <p className="robo-vazio">Este robô é uma rotina e não trabalha com pedidos.</p>
      ) : fila === null ? (
        <div className="alert alert-error" role="alert">
          Não foi possível carregar os pedidos.
          <button type="button" className="btn btn-secondary" onClick={onTentar}>
            Tentar de novo
          </button>
        </div>
      ) : fila.length === 0 ? (
        <p className="robo-vazio">Nenhum pedido esperando por este robô.</p>
      ) : (
        <ul className="robo-pedidos">
          {fila.map((item) => (
            <li key={item.par_id}>
              <ChipFila situacao={item.situacao} />
              <div className="robo-pedido-texto">
                <strong>
                  {item.protocolo} · {item.corretora}
                </strong>
                <p className="robo-sub">
                  Desde {quando(item.desde).toLowerCase()}
                  {porQue(item, robo, catalogo)}
                </p>
              </div>
              <Link
                to={`/cadastros/pedidos/${item.pedido_id}`}
                className="btn btn-secondary"
                aria-label={`Ver pedido ${item.protocolo}`}
              >
                Ver pedido
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RoboDetalheConteudo({ robo }: { robo: NomeRobo }) {
  const nome = NOME[robo];
  useDocumentTitle(`${nome} · Robôs`);

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const motivos = useMotivos();
  const catalogo = useCatalogo();
  const [recarga, setRecarga] = useState(0);
  const [rapido, setRapido] = useState(false);

  const recarregar = useCallback(() => setRecarga((n) => n + 1), []);
  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const ler = useMemo(
    () => (signal: AbortSignal, anterior: Visao | null) => lerVisao([robo], signal, anterior),
    [robo],
  );
  const { dados: visao } = useConsulta(ler, {
    onUnauthorized,
    recarga,
    intervaloMs: rapido ? REFETCH_DISPARO_MS : REFETCH_ROBOS_MS,
  });
  const { envios, disparar } = useDisparo(onUnauthorized, recarregar);

  const leitura = visao?.robos[robo];
  const envio = envios[robo];
  const cartao = visao?.cartoes?.find((c) => c.robo === robo) ?? null;
  const situacao = cartao ? situacaoDe(cartao, leitura, envio) : null;
  const correndo = situacao !== null && emAndamento(situacao);
  if (rapido !== correndo) setRapido(correndo);
  const detalhe = cartao && situacao ? detalheSituacao(situacao, cartao, catalogo, leitura, envio) : null;
  const impedimento = cartao && situacao ? motivoIndisponivel(cartao, situacao, user?.papel === 'gestor') : null;
  const rodadas = leitura?.rodadas ?? null;
  const ultima = rodadas?.[0];
  const dispararEste = () =>
    void disparar(
      robo,
      SEGURADORAS.includes(robo)
        ? (leitura?.fila ?? []).filter((i) => i.etapa === 'pronto').map((i) => i.par_id)
        : undefined,
      leitura,
    );

  return (
    <AppShell sectionTitle={nome} wide>
      <div className="robos-tela">
        <div className="robos-conteudo">
          <Link to="/robos" className="back-link robo-voltar">
            {IconArrowLeft}
            <span>Todos os robôs</span>
          </Link>

          <section className="robo-bloco" aria-labelledby="robo-titulo">
            <div className="robo-detalhe-topo">
              <div>
                <div className="robo-detalhe-nome">
                  <h1 id="robo-titulo" className="page-title">
                    {nome}
                  </h1>
                  {situacao ? <ChipSituacao situacao={situacao} /> : null}
                </div>
                <p className="robo-sub">{FUNCAO[robo]}</p>
                {detalhe ? (
                  <p className="robo-detalhe" role={envio?.mensagem ? 'alert' : 'status'}>
                    {detalhe}
                  </p>
                ) : null}
              </div>
              {cartao ? (
                <div className="robo-detalhe-acao">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={Boolean(impedimento)}
                    aria-describedby="robo-acao-nota"
                    onClick={dispararEste}
                  >
                    <Icone forma="disparar" /> Disparar
                  </button>
                  <p id="robo-acao-nota" className="robo-sub">
                    {impedimento ??
                      (SEGURADORAS.includes(robo)
                        ? 'Só prepara a prévia. O envio à seguradora pede a aprovação do gestor.'
                        : 'Roda a rotina uma vez, agora.')}
                  </p>
                </div>
              ) : null}
            </div>
            {cartao && situacao ? (
              <dl className="robo-fatos">
                <div>
                  <dt>Estado</dt>
                  <dd>{rotuloSituacao(situacao)}</dd>
                </div>
                <div>
                  <dt>Versão</dt>
                  <dd>{formatarVersaoRobo(cartao.versao).texto}</dd>
                </div>
                <div>
                  <dt>Última vez</dt>
                  <dd>{cartao.ultima_execucao ? quando(cartao.ultima_execucao) : 'Ainda não rodou'}</dd>
                </div>
                <div>
                  <dt>Próxima vez</dt>
                  <dd>{proximaVez(cartao)}</dd>
                </div>
              </dl>
            ) : visao ? (
              <div className="alert alert-error" role="alert">
                Não foi possível carregar o estado deste robô.
                <button type="button" className="btn btn-secondary" onClick={recarregar}>
                  Tentar de novo
                </button>
              </div>
            ) : null}
          </section>

          {!visao ? (
            <div className="skeleton-stack" role="status" aria-label="Carregando o robô">
              <div className="skeleton-block" style={{ height: 260 }} />
              <div className="skeleton-block" style={{ height: 200 }} />
              <div className="skeleton-block" style={{ height: 120 }} />
            </div>
          ) : (
            <>
              {rodadas === null ? (
                <div className="alert alert-error" role="alert">
                  Não foi possível carregar as rodadas.
                  <button type="button" className="btn btn-secondary" onClick={recarregar}>
                    Tentar de novo
                  </button>
                </div>
              ) : !ultima ? (
                <section className="robo-bloco" aria-label="Rodadas">
                  <h2 className="robo-titulo">Ainda sem rodadas</h2>
                  <p className="robo-vazio">Quando este robô rodar, as 3 últimas rodadas aparecem aqui.</p>
                </section>
              ) : (
                <>
                  <section className="robo-bloco" aria-labelledby="ultima-rodada-titulo">
                    <div className="robo-cabecalho">
                      <h2 id="ultima-rodada-titulo" className="robo-titulo">
                        Última rodada
                      </h2>
                      <ChipResultado resultado={ultima.resultado} />
                    </div>
                    <CorpoRodada
                      rodada={ultima}
                      motivos={motivos}
                      onTentarDeNovo={situacao === 'precisa' && !impedimento ? dispararEste : undefined}
                    />
                  </section>
                  <section className="robo-bloco" aria-labelledby="historico-titulo">
                    <div>
                      <h2 id="historico-titulo" className="robo-titulo">
                        Histórico
                      </h2>
                      <p className="robo-sub">As 3 rodadas mais recentes. Clique em uma para ver os detalhes.</p>
                    </div>
                    <ol className="robo-historico">
                      {rodadas.slice(0, 3).map((r) => (
                        <ItemHistorico key={r.id} rodada={r} motivos={motivos} />
                      ))}
                    </ol>
                  </section>
                </>
              )}
              <PedidosDoRobo robo={robo} fila={leitura?.fila ?? null} catalogo={catalogo} onTentar={recarregar} />
            </>
          )}
        </div>
      </div>
    </AppShell>
  );
}

function RoboNaoEncontrado() {
  return (
    <AppShell sectionTitle="Robô não encontrado">
      <section className="surface-card">
        <h1 className="page-title">Robô não encontrado</h1>
        <p className="surface-card-desc">Confira o endereço ou volte para a lista.</p>
        <Link to="/robos" className="btn btn-secondary">
          Ver todos os robôs
        </Link>
      </section>
    </AppShell>
  );
}

export function RoboDetalhePage({ robo }: { robo: string }) {
  useDocumentTitle('Robôs');
  const { user } = useAuth();
  if (!podeGerirCarteira(user?.papel)) return <AcessoRestrito />;
  return ehRobo(robo) ? <RoboDetalheConteudo robo={robo} /> : <RoboNaoEncontrado />;
}
