import { useEffect, useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import { ModalDialog } from '../../components/ModalDialog';
import { Link } from '../../router';
import {
  ETAPAS_PEDIDO,
  gerarLinkPedido,
  listarFila,
  SEGURADORAS,
  type Catalogo,
  type EtapaPedido,
  type ItemFila,
  type NomeRobo,
  type Visao,
} from './api';
import {
  contar,
  descreverFaltas,
  falhaPreparo,
  NOME,
  quando,
  ROTULO_ETAPA,
  useFocoDialogo,
} from './robosUtils';

export interface ListaPedidosProps {
  robo: NomeRobo | 'todos';
  etapa: EtapaPedido;
  onFechar: () => void;
  visao?: Visao | null;
  catalogo?: Catalogo;
  onDisparar?: (robo: NomeRobo) => void;
  onRecarregar?: () => void;
  onUnauthorized?: () => void;
}

interface ItemComRobo extends ItemFila {
  robo: NomeRobo;
}

interface EstadoLinkGerado {
  link: string;
  expira_em: string;
  copiado: boolean;
  copiaNegada: boolean;
}

async function tentarCopiarTexto(texto: string): Promise<boolean> {
  try {
    if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
      return false;
    }
    await navigator.clipboard.writeText(texto);
    return true;
  } catch {
    return false;
  }
}

export function ListaPedidos({
  robo,
  etapa,
  onFechar,
  visao,
  catalogo = {},
  onDisparar,
  onRecarregar,
  onUnauthorized,
}: ListaPedidosProps) {
  const chaveEntrada = `${robo}:${etapa}`;
  const [abaEscolhida, setAbaEscolhida] = useState<{ chave: string; aba: EtapaPedido } | null>(null);
  const abaAtiva = abaEscolhida?.chave === chaveEntrada ? abaEscolhida.aba : etapa;
  const mudarAba = (novaAba: EtapaPedido) => setAbaEscolhida({ chave: chaveEntrada, aba: novaAba });

  const [confirmandoId, setConfirmandoId] = useState<string | null>(null);
  const [gerandoId, setGerandoId] = useState<string | null>(null);
  // Links ficam exclusivamente em memória do componente; nunca em storage nem log.
  const [linksEmMemoria, setLinksEmMemoria] = useState<Record<string, EstadoLinkGerado>>({});
  const [errosLink, setErrosLink] = useState<Record<string, string>>({});

  // Busca autônoma caso ListaPedidos seja montada sem `visao` (ex.: teste isolado).
  const [recargaLocal, setRecargaLocal] = useState(0);
  const chaveCarga = `${robo}:${recargaLocal}`;
  const [cargaLocal, setCargaLocal] = useState<{
    chave: string;
    filas: Partial<Record<NomeRobo, ItemFila[] | null>>;
  } | null>(null);

  const wrapRef = useRef<HTMLDivElement | null>(null);
  useFocoDialogo(wrapRef, onFechar);

  useEffect(() => {
    if (visao !== undefined) return;
    const controller = new AbortController();
    const alvos = robo === 'todos' ? SEGURADORAS : [robo];
    void Promise.all(
      alvos.map(async (r): Promise<[NomeRobo, ItemFila[] | null]> => {
        try {
          const itens = await listarFila(r, controller.signal);
          return [r, itens];
        } catch (err: unknown) {
          if (controller.signal.aborted) return [r, null];
          if (err instanceof ApiError && err.status === 401) {
            onUnauthorized?.();
          }
          return [r, null];
        }
      }),
    ).then((pares) => {
      if (controller.signal.aborted) return;
      const filas: Partial<Record<NomeRobo, ItemFila[] | null>> = {};
      for (const [r, lista] of pares) filas[r] = lista;
      setCargaLocal({ chave: chaveCarga, filas });
    });
    return () => controller.abort();
  }, [robo, visao, chaveCarga, onUnauthorized]);

  const alvos: readonly NomeRobo[] = robo === 'todos' ? SEGURADORAS : [robo];
  const filasLocais = cargaLocal?.chave === chaveCarga ? cargaLocal.filas : null;
  const carregando = visao === undefined ? filasLocais === null : visao === null;

  const obterFila = (r: NomeRobo): ItemFila[] | null => {
    if (visao !== undefined) {
      return visao?.robos[r]?.fila ?? null;
    }
    return filasLocais?.[r] ?? null;
  };

  const falhouAlguma = !carregando && alvos.some((r) => obterFila(r) === null);
  const todosOsItens: ItemComRobo[] = carregando
    ? []
    : alvos.flatMap((r) => (obterFila(r) ?? []).map((item) => ({ ...item, robo: r })));

  const contagemPorEtapa: Record<EtapaPedido, number> = {
    falta_dado: 0,
    pronto: 0,
    previa: 0,
    esperando: 0,
  };
  for (const item of todosOsItens) {
    contagemPorEtapa[item.etapa] += 1;
  }

  const itensDaEtapa = todosOsItens.filter((item) => item.etapa === abaAtiva);
  const cartaoUnico =
    robo !== 'todos' ? (visao?.cartoes?.find((c) => c.robo === robo) ?? null) : null;
  const podeDispararDaqui =
    robo !== 'todos' &&
    onDisparar !== undefined &&
    abaAtiva === 'pronto' &&
    !cartaoUnico?.pausado_motivo &&
    itensDaEtapa.some((i) => i.situacao !== 'na_fila' && i.situacao !== 'rodando');

  const titulo = `${robo === 'todos' ? 'Todos os robôs' : NOME[robo]} · ${ROTULO_ETAPA[abaAtiva]}`;
  const descricao = carregando
    ? 'Carregando pedidos…'
    : falhouAlguma && todosOsItens.length === 0
      ? 'Erro ao carregar a lista de pedidos'
      : contar(itensDaEtapa.length, 'pedido nesta etapa', 'pedidos nesta etapa');

  function tentarDeNovo() {
    if (onRecarregar) onRecarregar();
    else setRecargaLocal((n) => n + 1);
  }

  async function confirmarGeracaoLink(pedidoId: string) {
    setGerandoId(pedidoId);
    setErrosLink((atual) => {
      const copia = { ...atual };
      delete copia[pedidoId];
      return copia;
    });
    try {
      const gerado = await gerarLinkPedido(pedidoId);
      const copiado = await tentarCopiarTexto(gerado.link);
      setLinksEmMemoria((atual) => ({
        ...atual,
        [pedidoId]: {
          link: gerado.link,
          expira_em: gerado.expira_em,
          copiado,
          copiaNegada: !copiado,
        },
      }));
      setConfirmandoId(null);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized?.();
        return;
      }
      const mensagem =
        error instanceof ApiError && error.status === 404
          ? 'Pedido não encontrado.'
          : error instanceof ApiError && error.status === 422
            ? 'Este pedido não tem cadastro aberto para gerar link.'
            : 'Não foi possível gerar o link agora. Tente de novo.';
      setErrosLink((atual) => ({ ...atual, [pedidoId]: mensagem }));
      setConfirmandoId(null);
    } finally {
      setGerandoId(null);
    }
  }

  async function copiarLinkExistente(pedidoId: string) {
    const info = linksEmMemoria[pedidoId];
    if (!info) return;
    const copiado = await tentarCopiarTexto(info.link);
    setLinksEmMemoria((atual) => ({
      ...atual,
      [pedidoId]: {
        ...info,
        copiado,
        copiaNegada: !copiado,
      },
    }));
  }

  return (
    <ModalDialog
      open
      size="drawer"
      title={titulo}
      description={descricao}
      onClose={onFechar}
      footer={
        <div className="robo-drawer-foot">
          {podeDispararDaqui && onDisparar ? (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onDisparar(robo)}
            >
              Disparar {NOME[robo]}
            </button>
          ) : null}
          <button type="button" className="btn btn-secondary" onClick={onFechar}>
            Fechar
          </button>
        </div>
      }
    >
      <div ref={wrapRef} className="robo-drawer-conteudo">
        <div className="drawer-tabs" role="tablist" aria-label="Etapas dos pedidos">
          {ETAPAS_PEDIDO.map((chave) => {
            const selecionada = abaAtiva === chave;
            return (
              <button
                key={chave}
                type="button"
                role="tab"
                aria-selected={selecionada}
                className={`filter-btn${selecionada ? ' active' : ''}`}
                onClick={() => mudarAba(chave)}
              >
                {ROTULO_ETAPA[chave]} ({contagemPorEtapa[chave]})
              </button>
            );
          })}
        </div>

        {carregando ? (
          <div className="skeleton-stack" role="status" aria-label="Carregando pedidos">
            <div className="skeleton-block" style={{ height: 84 }} />
            <div className="skeleton-block" style={{ height: 84 }} />
          </div>
        ) : falhouAlguma && todosOsItens.length === 0 ? (
          <div className="alert alert-error" role="alert">
            <span>Não foi possível carregar os pedidos deste robô.</span>
            <button type="button" className="btn btn-secondary" onClick={tentarDeNovo}>
              Tentar de novo
            </button>
          </div>
        ) : (
          <>
            {falhouAlguma ? (
              <div className="alert alert-error" role="alert">
                <span>Alguns pedidos não puderam ser carregados agora.</span>
                <button type="button" className="btn btn-secondary" onClick={tentarDeNovo}>
                  Tentar de novo
                </button>
              </div>
            ) : null}

            {itensDaEtapa.length === 0 ? (
              <p className="robo-vazio">Nenhum pedido nesta etapa agora.</p>
            ) : (
              <div className="robo-orders-lista">
                {itensDaEtapa.map((item) => {
                  const linkGerado = linksEmMemoria[item.pedido_id];
                  const erroLink = errosLink[item.pedido_id];
                  const confirmando = confirmandoId === item.pedido_id;
                  const gerando = gerandoId === item.pedido_id;
                  const falhaAnterior = falhaPreparo(item, item.robo, catalogo);

                  return (
                    <article key={`${item.robo}-${item.par_id}`} className="order-card">
                      <div className="order-top">
                        <span className="order-name">{item.corretora}</span>
                        <span className="order-proto">{item.protocolo}</span>
                      </div>

                      {abaAtiva === 'falta_dado' ? (
                        <>
                          <p className="order-detail">
                            <strong>O que falta:</strong> {descreverFaltas(item.faltas)}
                          </p>

                          {erroLink ? (
                            <div className="alert alert-error" role="alert">
                              {erroLink}
                            </div>
                          ) : null}

                          {confirmando ? (
                            <div className="robo-link-confirmacao" role="alert">
                              <p>
                                Gerar um novo link faz o link anterior deixar de valer. O novo link
                                vale por 7 dias. Deseja gerar agora?
                              </p>
                              <div className="robo-link-acoes">
                                <button
                                  type="button"
                                  className="btn btn-primary"
                                  disabled={gerando}
                                  onClick={() => void confirmarGeracaoLink(item.pedido_id)}
                                >
                                  {gerando ? 'Gerando…' : 'Confirmar e gerar link'}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-secondary"
                                  disabled={gerando}
                                  onClick={() => setConfirmandoId(null)}
                                >
                                  Cancelar
                                </button>
                              </div>
                            </div>
                          ) : null}

                          {linkGerado && !confirmando ? (
                            <div className="robo-link-gerado" role="status">
                              <p className="order-detail">
                                {linkGerado.copiaNegada
                                  ? 'Não foi possível copiar automaticamente. Copie o link no campo abaixo (vale até '
                                  : 'Link copiado! Ele aparece só agora e o anterior deixou de valer (vale até '}
                                {quando(linkGerado.expira_em).toLowerCase()}).
                              </p>
                              <div className="invite-link-box">
                                <input
                                  type="text"
                                  className="input"
                                  readOnly
                                  value={linkGerado.link}
                                  aria-label={`Link de completar para ${item.corretora}`}
                                  onFocus={(e) => e.currentTarget.select()}
                                />
                                <button
                                  type="button"
                                  className="btn btn-secondary"
                                  onClick={() => void copiarLinkExistente(item.pedido_id)}
                                >
                                  {linkGerado.copiado ? 'Link copiado' : 'Copiar link'}
                                </button>
                              </div>
                            </div>
                          ) : null}

                          <div className="order-actions">
                            <span className="robo-sub">{NOME[item.robo]}</span>
                            <div className="robo-link-acoes">
                              <Link
                                to={`/cadastros/pedidos/${item.pedido_id}`}
                                className="btn btn-secondary"
                              >
                                Abrir pedido
                              </Link>
                              {!confirmando ? (
                                <button
                                  type="button"
                                  className="btn btn-secondary"
                                  onClick={() => setConfirmandoId(item.pedido_id)}
                                >
                                  {linkGerado ? 'Gerar novo link' : 'Gerar link de completar'}
                                </button>
                              ) : null}
                            </div>
                          </div>
                        </>
                      ) : null}

                      {abaAtiva === 'pronto' ? (
                        <>
                          <p className="order-detail">
                            {item.situacao === 'rodando'
                              ? 'Preenchendo o site da seguradora agora.'
                              : item.situacao === 'na_fila'
                                ? 'Na fila do robô para preencher a prévia.'
                                : falhaAnterior
                                  ? `Última tentativa: ${falhaAnterior}. Pronto para tentar de novo.`
                                  : 'Dados e documentos conferidos. Pronto para preencher a prévia.'}
                          </p>
                          <div className="order-actions">
                            <span className="robo-sub">{NOME[item.robo]}</span>
                            <Link
                              to={`/cadastros/pedidos/${item.pedido_id}`}
                              className="btn btn-secondary"
                            >
                              Abrir pedido
                            </Link>
                          </div>
                        </>
                      ) : null}

                      {abaAtiva === 'previa' ? (
                        <>
                          <p className="order-detail">
                            <strong>Situação:</strong> Prévia pronta desde{' '}
                            {quando(item.desde).toLowerCase()}. Nada foi enviado para a seguradora.
                          </p>
                          <div className="order-actions">
                            <span className="robo-sub">Robô: {NOME[item.robo]}</span>
                            <Link
                              to={`/cadastros/pedidos/${item.pedido_id}`}
                              className="btn btn-primary"
                            >
                              Abrir o pedido para aprovar
                            </Link>
                          </div>
                        </>
                      ) : null}

                      {abaAtiva === 'esperando' ? (
                        <>
                          <p className="order-detail">
                            {item.motivo === 'envio_sem_reconciliacao' ||
                            item.preparo_situacao === 'envio_indeterminado' ? (
                              <strong>Confirme com a seguradora se o envio chegou.</strong>
                            ) : (
                              <>
                                Desde {quando(item.desde).toLowerCase()} · Aguardando resposta da
                                seguradora.
                              </>
                            )}
                          </p>
                          <div className="order-actions">
                            <span className="robo-sub">{NOME[item.robo]}</span>
                            <Link
                              to={`/cadastros/pedidos/${item.pedido_id}`}
                              className="btn btn-secondary"
                            >
                              Abrir pedido
                            </Link>
                          </div>
                        </>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>
    </ModalDialog>
  );
}
