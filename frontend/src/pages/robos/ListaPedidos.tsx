import { useCallback, useId, useRef, useState, type KeyboardEvent } from 'react';
import { ApiError } from '../../api/client';
import { ModalDialog } from '../../components/ModalDialog';
import { Link } from '../../router';
import {
  ETAPAS_PEDIDO,
  gerarLinkPedido,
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
  visao: Visao | null;
  catalogo?: Catalogo;
  onDisparar?: (robo: NomeRobo) => void;
  onRecarregar: () => void;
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
  // O pai remonta a lista (key) a cada abertura, então a aba inicial é sempre `etapa`.
  const [abaAtiva, mudarAba] = useState<EtapaPedido>(etapa);
  const baseId = useId();
  const idAba = (chave: EtapaPedido) => `${baseId}-aba-${chave}`;
  const idPainel = `${baseId}-painel`;

  const [confirmandoId, setConfirmandoId] = useState<string | null>(null);
  const [gerandoId, setGerandoId] = useState<string | null>(null);
  // Links ficam exclusivamente em memória do componente; nunca em storage nem log.
  const [linksEmMemoria, setLinksEmMemoria] = useState<Record<string, EstadoLinkGerado>>({});
  const [errosLink, setErrosLink] = useState<Record<string, string>>({});

  const wrapRef = useRef<HTMLDivElement | null>(null);
  useFocoDialogo(wrapRef, onFechar);

  const alvos: readonly NomeRobo[] = robo === 'todos' ? SEGURADORAS : [robo];
  const carregando = visao === null;

  const obterFila = (r: NomeRobo): ItemFila[] | null => visao?.robos[r]?.fila ?? null;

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

  const rotuloEtapa = (etapa: EtapaPedido) => robo === 'zurich' && etapa === 'previa' ? 'Prévia documental' : ROTULO_ETAPA[etapa];
  const titulo = `${robo === 'todos' ? 'Todos os robôs' : NOME[robo]} · ${rotuloEtapa(abaAtiva)}`;
  const descricao = carregando
    ? 'Carregando pedidos…'
    : falhouAlguma && todosOsItens.length === 0
      ? 'Erro ao carregar a lista de pedidos'
      : contar(itensDaEtapa.length, 'pedido nesta etapa', 'pedidos nesta etapa');

  // Função estável: o foco vai para a confirmação só quando ela aparece.
  const focarConfirmacao = useCallback((el: HTMLDivElement | null) => el?.focus(), []);

  function teclaNaAba(event: KeyboardEvent<HTMLButtonElement>, indice: number) {
    const ultimo = ETAPAS_PEDIDO.length - 1;
    const destino =
      event.key === 'ArrowRight'
        ? (indice + 1) % ETAPAS_PEDIDO.length
        : event.key === 'ArrowLeft'
          ? (indice + ultimo) % ETAPAS_PEDIDO.length
          : event.key === 'Home'
            ? 0
            : event.key === 'End'
              ? ultimo
              : null;
    if (destino === null) return;
    event.preventDefault();
    const chave = ETAPAS_PEDIDO[destino]!;
    mudarAba(chave);
    document.getElementById(idAba(chave))?.focus();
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
            : error instanceof ApiError && error.status === 503
              ? 'O portal do corretor ainda não está configurado, então o link não pode ser gerado.'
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
          {ETAPAS_PEDIDO.map((chave, indice) => {
            const selecionada = abaAtiva === chave;
            return (
              <button
                key={chave}
                id={idAba(chave)}
                type="button"
                role="tab"
                aria-selected={selecionada}
                aria-controls={idPainel}
                tabIndex={selecionada ? 0 : -1}
                className={`filter-btn${selecionada ? ' active' : ''}`}
                onClick={() => mudarAba(chave)}
                onKeyDown={(event) => teclaNaAba(event, indice)}
              >
                {rotuloEtapa(chave)} ({contagemPorEtapa[chave]})
              </button>
            );
          })}
        </div>

        <div id={idPainel} role="tabpanel" aria-labelledby={idAba(abaAtiva)}>
        {carregando ? (
          <div className="skeleton-stack" role="status" aria-label="Carregando pedidos">
            <div className="skeleton-block" style={{ height: 84 }} />
            <div className="skeleton-block" style={{ height: 84 }} />
          </div>
        ) : falhouAlguma && todosOsItens.length === 0 ? (
          <div className="alert alert-error" role="alert">
            <span>Não foi possível carregar os pedidos deste robô.</span>
            <button type="button" className="btn btn-secondary" onClick={onRecarregar}>
              Tentar de novo
            </button>
          </div>
        ) : (
          <>
            {falhouAlguma ? (
              <div className="alert alert-error" role="alert">
                <span>Alguns pedidos não puderam ser carregados agora.</span>
                <button type="button" className="btn btn-secondary" onClick={onRecarregar}>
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
                            <div
                              ref={focarConfirmacao}
                              tabIndex={-1}
                              className="robo-link-confirmacao"
                              role="alert"
                            >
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
                            {item.preparo_situacao === 'previa_pronta' &&
                            (item.situacao === 'rodando' || item.situacao === 'na_fila')
                              ? 'Envio aprovado em andamento'
                              : item.situacao === 'rodando'
                              ? item.robo === 'zurich' ? 'Conferindo os documentos agora.' : 'Preenchendo o site da seguradora agora.'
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
                            <strong>Situação:</strong> Prévia pronta. Atualizado:{' '}
                            {quando(item.desde).toLowerCase()}. Nada foi enviado para a seguradora.
                          </p>
                          <div className="order-actions">
                            <span className="robo-sub">Robô: {NOME[item.robo]}</span>
                            <Link
                              to={`/cadastros/pedidos/${item.pedido_id}`}
                              className="btn btn-primary"
                            >
                              {item.robo === 'zurich' ? 'Conferir prévia documental' : 'Abrir o pedido para aprovar'}
                            </Link>
                          </div>
                        </>
                      ) : null}

                      {abaAtiva === 'esperando' ? (
                        <>
                          <p className="order-detail">
                            {item.motivo === 'envio_indeterminado' ? (
                              <strong>
                                O robô clicou em enviar, mas não confirmou. Confira no site da
                                seguradora.
                              </strong>
                            ) : item.motivo === 'envio_sem_reconciliacao' ||
                              item.preparo_situacao === 'envio_indeterminado' ? (
                              <strong>Confirme com a seguradora se o envio chegou.</strong>
                            ) : (
                              <>
                                Atualizado: {quando(item.desde).toLowerCase()} · Aguardando resposta da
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
      </div>
    </ModalDialog>
  );
}
