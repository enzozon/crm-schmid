import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent,
} from 'react';
import { podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconArrowLeft } from '../../components/Icons';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { ETAPAS_PEDIDO, SEGURADORAS, type EtapaPedido, type NomeRobo } from './api';
import { CartaoPedido, type PedidoDoRobo } from './CartaoPedido';
import { AvisoSemAtualizacao } from './Chips';
import { AvisoFalhaParcial } from './NavegacaoRobos';
import { AcessoRestrito } from './RobosPage';
import { caminhoPipeline, contar, NOME, ROTULO_CURTO, ROTULO_ETAPA } from './robosUtils';
import { useLinksPedido } from './useLinksPedido';
import { useTelaRobos } from './useTelaRobos';
import './robos.css';

const DICA_ETAPA: Record<EtapaPedido, string> = {
  falta_dado: 'Falta completar ou conferir',
  pronto: 'O robô já pode preencher',
  previa: 'Você confere antes do envio',
  esperando: 'Enviado, sem resposta ainda',
};

/** Endereço inválido cai em "todos" e "falta_dado". Rotinas não têm pedidos. */
export function lerParametrosPipeline(search: string): {
  robo: NomeRobo | 'todos';
  etapa: EtapaPedido;
} {
  const params = new URLSearchParams(search);
  return {
    robo: SEGURADORAS.find((r) => r === params.get('robo')) ?? 'todos',
    etapa: ETAPAS_PEDIDO.find((e) => e === params.get('etapa')) ?? 'falta_dado',
  };
}

const TELA_ESTREITA = '(max-width: 720px)';
const temMatchMedia = () => typeof window.matchMedia === 'function';

function useTelaEstreita(): boolean {
  return useSyncExternalStore(
    (avisar) => {
      if (!temMatchMedia()) return () => undefined;
      const consulta = window.matchMedia(TELA_ESTREITA);
      consulta.addEventListener('change', avisar);
      return () => consulta.removeEventListener('change', avisar);
    },
    () => temMatchMedia() && window.matchMedia(TELA_ESTREITA).matches,
  );
}

function PipelineConteudo() {
  const { location, navigate } = useRouter();
  const { robo, etapa } = lerParametrosPipeline(location.search);
  const estreita = useTelaEstreita();
  const baseId = useId();
  const idAba = (chave: EtapaPedido) => `${baseId}-aba-${chave}`;
  const idTitulo = (chave: EtapaPedido) => `${baseId}-titulo-${chave}`;
  const idPainel = `${baseId}-painel`;

  // Substitui o endereço: o voltar do navegador leva à tela anterior, não à etapa anterior.
  const irPara = (novoRobo: NomeRobo | 'todos', novaEtapa: EtapaPedido) =>
    navigate(caminhoPipeline(novoRobo, novaEtapa), { replace: true, state: location.state });

  // O foco vai para a coluna ao abrir a página e em "Ver prévias", nunca ao trocar de aba ou robô.
  const colunaAtiva = useRef<HTMLElement | null>(null);
  const [pedidosFoco, setPedidosFoco] = useState(0);
  useEffect(() => {
    colunaAtiva.current?.focus({ preventScroll: estreita });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pedidosFoco]);

  const { visao, cartoes, catalogo, semAtualizacao, recarregar, onUnauthorized, abrirDisparo, janelaDisparo } =
    useTelaRobos((alvo) => {
      irPara(alvo, 'previa');
      setPedidosFoco((n) => n + 1);
    });
  const links = useLinksPedido(onUnauthorized);

  const alvos: readonly NomeRobo[] = robo === 'todos' ? SEGURADORAS : [robo];
  const filaDe = (r: NomeRobo) => visao?.robos[r]?.fila ?? null;
  const semFila = visao ? alvos.filter((r) => filaDe(r) === null) : [];
  const pedidos: PedidoDoRobo[] = alvos.flatMap((r) =>
    (filaDe(r) ?? []).map((item) => ({ ...item, robo: r })),
  );
  const porEtapa = (chave: EtapaPedido) => pedidos.filter((p) => p.etapa === chave);
  const totalDe = (r: NomeRobo | 'todos') =>
    r === 'todos'
      ? SEGURADORAS.reduce((soma, s) => soma + (filaDe(s)?.length ?? 0), 0)
      : filaDe(r)?.length;

  const pausa = cartoes?.find((c) => c.robo === robo)?.pausado_motivo;
  const daParaDisparar =
    robo !== 'todos' &&
    !pausa &&
    porEtapa('pronto').some((p) => p.situacao !== 'na_fila' && p.situacao !== 'rodando');

  const origem = location.state?.from;
  const voltar = origem?.startsWith('/robos') ? origem : '/robos';
  const roboDeOrigem = SEGURADORAS.find((r) => voltar === `/robos/${r}`);

  function teclaNaAba(event: KeyboardEvent<HTMLButtonElement>, indice: number) {
    const ultimo = ETAPAS_PEDIDO.length - 1;
    const destino = {
      ArrowRight: indice === ultimo ? 0 : indice + 1,
      ArrowLeft: indice === 0 ? ultimo : indice - 1,
      Home: 0,
      End: ultimo,
    }[event.key];
    if (destino === undefined) return;
    event.preventDefault();
    const chave = ETAPAS_PEDIDO[destino]!;
    irPara(robo, chave);
    document.getElementById(idAba(chave))?.focus();
  }

  return (
    <AppShell sectionTitle="Pedidos dos robôs" wide>
      <div className="robos-tela">
        <div className="robos-conteudo pipe">
          <Link to={voltar} className="back-link robo-voltar">
            {IconArrowLeft}
            <span>
              Voltar para{' '}
              {voltar === '/robos/estudio'
                ? 'o Estúdio 3D'
                : roboDeOrigem
                  ? NOME[roboDeOrigem]
                  : 'robôs'}
            </span>
          </Link>

          <div className="pipe-cabecalho">
            <div>
              <h1 className="page-title">Pedidos por etapa</h1>
              <p className="robo-sub">
                {visao ? contar(pedidos.length, 'pedido', 'pedidos') + ' na fila' : 'Carregando…'}
              </p>
            </div>
            <div className="pipe-robos" role="group" aria-label="Robô">
              {(['todos', ...SEGURADORAS] as const).map((r) => (
                <button
                  key={r}
                  type="button"
                  className={`pipe-robo${r === 'todos' ? '' : ` robo-marca robo-cor-${r}`}`}
                  aria-pressed={robo === r}
                  onClick={() => irPara(r, etapa)}
                >
                  {r === 'todos' ? 'Todos' : NOME[r]}{' '}
                  <span className="pipe-robo-total">{visao ? (totalDe(r) ?? '–') : ''}</span>
                </button>
              ))}
            </div>
          </div>

          {semAtualizacao && visao ? <AvisoSemAtualizacao boaEm={visao.boaEm} /> : null}
          <AvisoFalhaParcial
            oQue="os pedidos"
            nomes={semFila.map((r) => NOME[r])}
            onRecarregar={recarregar}
          />

          {estreita ? (
            <div className="pipe-abas" role="tablist" aria-label="Etapas dos pedidos">
              {ETAPAS_PEDIDO.map((chave, indice) => (
                <button
                  key={chave}
                  id={idAba(chave)}
                  type="button"
                  role="tab"
                  aria-selected={etapa === chave}
                  aria-controls={etapa === chave ? idPainel : undefined}
                  tabIndex={etapa === chave ? 0 : -1}
                  className={`pipe-aba pipe-${chave}`}
                  onClick={() => irPara(robo, chave)}
                  onKeyDown={(event) => teclaNaAba(event, indice)}
                >
                  <strong>{visao ? porEtapa(chave).length : '–'}</strong>
                  <span>{ROTULO_CURTO[chave]}</span>
                </button>
              ))}
            </div>
          ) : null}

          {visao && semFila.length === alvos.length ? null : (
            <div className="pipe-quadro">
              {ETAPAS_PEDIDO.filter((chave) => !estreita || chave === etapa).map((chave) => {
                const itens = porEtapa(chave);
                const ativa = chave === etapa;
                return (
                  <section
                    key={chave}
                    ref={ativa ? colunaAtiva : undefined}
                    id={estreita ? idPainel : undefined}
                    role={estreita ? 'tabpanel' : undefined}
                    aria-labelledby={estreita ? idAba(chave) : idTitulo(chave)}
                    aria-current={ativa && !estreita ? 'true' : undefined}
                    tabIndex={-1}
                    className={`pipe-coluna pipe-${chave}`}
                  >
                    <div className="pipe-topo">
                      <div>
                        <h2 id={idTitulo(chave)} className="pipe-titulo">
                          {ROTULO_ETAPA[chave]}
                        </h2>
                        <p className="pipe-dica">{DICA_ETAPA[chave]}</p>
                      </div>
                      <span className="pipe-total">{visao ? itens.length : '–'}</span>
                    </div>

                    {chave === 'pronto' && robo !== 'todos' && (pausa || daParaDisparar) ? (
                      <div className="pipe-acao">
                        {pausa ? (
                          <p className="robo-sub">Disparo pausado: {pausa}</p>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-primary"
                            onClick={() => abrirDisparo(robo)}
                          >
                            Disparar {NOME[robo]}
                          </button>
                        )}
                      </div>
                    ) : null}

                    <div className="pipe-rolagem">
                      {!visao ? (
                        <div
                          className="skeleton-stack"
                          role={ativa ? 'status' : undefined}
                          aria-label={ativa ? 'Carregando pedidos' : undefined}
                        >
                          <div className="skeleton-block" style={{ height: 96 }} />
                          <div className="skeleton-block" style={{ height: 96 }} />
                        </div>
                      ) : itens.length === 0 ? (
                        <p className="pipe-vazia">Nenhum pedido nesta etapa agora.</p>
                      ) : (
                        itens.map((item) => (
                          <CartaoPedido
                            key={`${item.robo}-${item.par_id}`}
                            item={item}
                            mostrarRobo={robo === 'todos'}
                            catalogo={catalogo}
                            links={links}
                          />
                        ))
                      )}
                    </div>
                  </section>
                );
              })}
            </div>
          )}
        </div>
        {janelaDisparo}
      </div>
    </AppShell>
  );
}

export function PipelinePage() {
  useDocumentTitle('Pedidos por etapa · Robôs');
  const { user } = useAuth();
  if (!podeGerirCarteira(user?.papel)) return <AcessoRestrito />;
  return <PipelineConteudo />;
}
