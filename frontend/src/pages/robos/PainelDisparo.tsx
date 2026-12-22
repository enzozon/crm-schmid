import { useMemo, useRef, useState } from 'react';
import { ModalDialog } from '../../components/ModalDialog';
import type { Catalogo, ItemFila, NomeRobo, RespostaDisparo } from './api';
import { SeloEstado } from './Chips';
import type { Envio } from './disparo';
import { contar, falhaPreparo, motivoRecusado, NOME, useFocoDialogo } from './robosUtils';

const LIMITE_SELECAO = 100;

export interface PainelDisparoProps {
  robo: NomeRobo;
  fila: ItemFila[] | null;
  lidaEm: number;
  envio?: Envio;
  catalogo: Catalogo;
  onConfirmar: (parIds: string[]) => Promise<RespostaDisparo | null>;
  onRecarregar: () => void;
  onVerPrevias: () => void;
  onClose: () => void;
}

interface PedidoLote {
  par_id: string;
  pedido_id: string;
  protocolo: string;
  corretora: string;
}

function estadoPedidoNoLote(
  pedido: PedidoLote,
  fila: ItemFila[] | null,
  lidaEm: number,
  envio: Envio | undefined,
  robo: NomeRobo,
  catalogo: Catalogo,
): {
  tom: 'success' | 'warn' | 'error' | 'neutral';
  rotulo: string;
  detalhe: string | null;
} {
  if (!envio || envio.fase === 'enviando') {
    return { tom: 'warn', rotulo: 'Enviando para a fila…', detalhe: null };
  }
  if (envio.fase === 'falhou') {
    return { tom: 'error', rotulo: 'Não disparado', detalhe: envio.mensagem };
  }

  const ignorado = envio.ignorados.find((i) => i.par_id === pedido.par_id);
  if (ignorado && ignorado.motivo !== 'ja_na_fila') {
    return {
      tom: 'error',
      rotulo: 'Ignorado',
      detalhe: motivoRecusado(ignorado, robo, catalogo),
    };
  }

  const leituraNova = lidaEm >= envio.em;
  const atual = fila?.find((i) => i.par_id === pedido.par_id);
  if (!leituraNova) {
    return {
      tom: 'warn',
      rotulo: ignorado?.motivo === 'ja_na_fila' ? 'Já estava na fila' : 'Na fila',
      detalhe: null,
    };
  }

  if (!atual) {
    return { tom: 'neutral', rotulo: 'Saiu da fila', detalhe: null };
  }
  if (atual.etapa === 'previa' || atual.situacao === 'previa_pronta') {
    return { tom: 'success', rotulo: 'Prévia pronta', detalhe: 'Pronta para conferir no pedido.' };
  }
  if (atual.situacao === 'rodando') {
    return { tom: 'warn', rotulo: 'Rodando', detalhe: robo === 'zurich' ? 'Conferindo documentos…' : 'Preenchendo o site da seguradora…' };
  }
  if (atual.situacao === 'na_fila') {
    return { tom: 'warn', rotulo: 'Na fila', detalhe: null };
  }
  if (atual.etapa === 'pronto' && atual.situacao === 'esperando') {
    const falha = falhaPreparo(atual, robo, catalogo);
    if (falha) {
      return { tom: 'error', rotulo: 'Falhou', detalhe: falha };
    }
  }
  return { tom: 'neutral', rotulo: 'Atualizado', detalhe: null };
}

export function PainelDisparo({
  robo,
  fila,
  lidaEm,
  envio,
  catalogo,
  onConfirmar,
  onRecarregar,
  onVerPrevias,
  onClose,
}: PainelDisparoProps) {
  const nome = NOME[robo];
  const disponiveis = useMemo(
    () =>
      (fila ?? []).filter(
        (item) =>
          item.etapa === 'pronto' && item.situacao !== 'na_fila' && item.situacao !== 'rodando',
      ),
    [fila],
  );

  // Marca tudo só na primeira fila válida; depois a escolha da pessoa vale, mesmo após falha de carga.
  const [marcados, setMarcados] = useState<ReadonlySet<string> | null>(null);
  if (marcados === null && fila !== null) {
    setMarcados(new Set(disponiveis.slice(0, LIMITE_SELECAO).map((p) => p.par_id)));
  }
  const [loteEnviado, setLoteEnviado] = useState<PedidoLote[] | null>(null);

  const enviando = envio?.fase === 'enviando';
  const wrapRef = useRef<HTMLDivElement | null>(null);
  useFocoDialogo(wrapRef, onClose, enviando);

  // Só conta quem ainda está na fila: ids de pedidos que saíram não ocupam vaga.
  const escolhidos = disponiveis.filter((p) => marcados?.has(p.par_id)).slice(0, LIMITE_SELECAO);
  const atingiuLimite = escolhidos.length >= LIMITE_SELECAO;

  function alternar(parId: string) {
    setMarcados((atual) => {
      const novo = new Set(atual);
      if (novo.has(parId)) {
        novo.delete(parId);
      } else if (disponiveis.filter((p) => novo.has(p.par_id)).length < LIMITE_SELECAO) {
        novo.add(parId);
      }
      return novo;
    });
  }

  async function confirmar() {
    if (escolhidos.length === 0 || enviando) return;
    const snapshot: PedidoLote[] = escolhidos.map((p) => ({
      par_id: p.par_id,
      pedido_id: p.pedido_id,
      protocolo: p.protocolo,
      corretora: p.corretora,
    }));
    setLoteEnviado(snapshot);
    await onConfirmar(snapshot.map((p) => p.par_id));
  }

  const estadosLote = loteEnviado?.map((pedido) => ({
    pedido,
    estado: estadoPedidoNoLote(pedido, fila, lidaEm, envio, robo, catalogo),
  }));

  const temPreviaPronta = Boolean(
    estadosLote?.some((e) => e.estado.rotulo === 'Prévia pronta') ||
      (fila ?? []).some((i) => i.etapa === 'previa'),
  );

  return (
    <ModalDialog
      open
      size="wide"
      title={`Disparar ${nome}`}
      description={
        loteEnviado
          ? 'Acompanhe o andamento de cada pedido marcado.'
          : 'Marque os pedidos prontos que o robô deve preencher agora.'
      }
      onClose={onClose}
      footer={
        loteEnviado ? (
          <>
            <span className="robo-painel-resumo" role="status">
              {enviando
                ? 'Enviando pedidos selecionados…'
                : envio?.fase === 'falhou'
                  ? envio.mensagem
                  : `${contar(envio?.disparados ?? 0, 'pedido na fila', 'pedidos na fila')}${
                      (envio?.recusados.length ?? 0) > 0
                        ? ` · ${contar(envio?.recusados.length ?? 0, 'ignorado', 'ignorados')}`
                        : ''
                    }`}
            </span>
            {temPreviaPronta ? (
              <button type="button" className="btn btn-secondary" onClick={onVerPrevias}>
                {robo === 'zurich' ? 'Ver prévias documentais' : robo === 'youse' ? 'Conferir prévias' : 'Ver prévias para aprovar'}
              </button>
            ) : null}
            <button
              key="fechar-disparo"
              type="button"
              className="btn btn-primary"
              autoFocus
              disabled={enviando}
              onClick={onClose}
            >
              Fechar
            </button>
          </>
        ) : (
          <>
            <span className="robo-painel-resumo" role="status">
              {escolhidos.length === 0
                ? 'Marque pelo menos 1 pedido'
                : contar(escolhidos.length, 'pedido marcado', 'pedidos marcados')}
            </span>
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Cancelar
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={escolhidos.length === 0 || fila === null}
              onClick={() => void confirmar()}
            >
              Confirmar disparo ({escolhidos.length})
            </button>
          </>
        )
      }
    >
      <div ref={wrapRef} className="robo-painel-corpo">
        <div className="notice-box">
          {robo === 'zurich'
            ? 'O robô vai conferir os documentos e gerar uma prévia documental. O envio Zurich aguarda homologação.'
            : 'O robô vai preencher o site da seguradora e parar na prévia. Nada é enviado.'}
        </div>

        {fila === null ? (
          <div className="alert alert-error" role="alert">
            <span>Não foi possível carregar os pedidos prontos deste robô.</span>
            <button type="button" className="btn btn-secondary" onClick={onRecarregar}>
              Tentar de novo
            </button>
          </div>
        ) : loteEnviado && estadosLote ? (
          <>
            {envio?.fase === 'falhou' && envio.mensagem ? (
              <div className="alert alert-error" role="alert">
                {envio.mensagem}
              </div>
            ) : null}
            <ul className="sim-steps" aria-label="Andamento por pedido" aria-live="polite">
              {estadosLote.map(({ pedido, estado }) => (
                <li
                  key={pedido.par_id}
                  className={`sim-step${
                    estado.tom === 'success'
                      ? ' sim-step-done'
                      : estado.tom === 'warn'
                        ? ' sim-step-active'
                        : ''
                  }`}
                >
                  <div className="sim-step-info">
                    <div className="order-top">
                      <strong>{pedido.corretora}</strong>
                      <span className="order-proto">{pedido.protocolo}</span>
                    </div>
                    {estado.detalhe ? <p className="robo-sub">{estado.detalhe}</p> : null}
                  </div>
                  <SeloEstado tom={estado.tom}>{estado.rotulo}</SeloEstado>
                </li>
              ))}
            </ul>
          </>
        ) : disponiveis.length === 0 ? (
          <p className="robo-vazio">Nenhum pedido pronto para disparar neste momento.</p>
        ) : (
          <>
            {disponiveis.length > LIMITE_SELECAO ? (
              <p className="robo-sub">
                Mostrando {disponiveis.length} pedidos prontos (máximo de {LIMITE_SELECAO} por
                disparo).
              </p>
            ) : null}
            <div className="check-list" role="group" aria-label="Pedidos prontos para disparar">
              {disponiveis.map((pedido) => {
                const marcado = Boolean(marcados?.has(pedido.par_id));
                const desabilitado = !marcado && atingiuLimite;
                const falha = falhaPreparo(pedido, robo, catalogo);
                return (
                  <label
                    key={pedido.par_id}
                    className={`check-row${desabilitado ? ' check-row-disabled' : ''}`}
                  >
                    <input
                      type="checkbox"
                      checked={marcado}
                      disabled={desabilitado}
                      onChange={() => alternar(pedido.par_id)}
                    />
                    <div className="check-row-info">
                      <div className="order-top">
                        <strong>{pedido.corretora}</strong>
                        <span className="order-proto">{pedido.protocolo}</span>
                      </div>
                      <span className="robo-sub">
                        {falha
                          ? `Última tentativa: ${falha}`
                          : 'Dados e documentos conferidos. Pronto para preencher a prévia.'}
                      </span>
                    </div>
                  </label>
                );
              })}
            </div>
          </>
        )}
      </div>
    </ModalDialog>
  );
}
