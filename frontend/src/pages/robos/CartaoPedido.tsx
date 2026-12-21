import { useCallback, useState, type ReactNode } from 'react';
import { Link } from '../../router';
import type { Catalogo, ItemFila, NomeRobo } from './api';
import { descreverFaltas, falhaPreparo, NOME, quando } from './robosUtils';
import type { LinksPedido } from './useLinksPedido';

export interface PedidoDoRobo extends ItemFila {
  robo: NomeRobo;
}

function AbrirPedido({ item }: { item: PedidoDoRobo }) {
  const previa = item.etapa === 'previa';
  return (
    <Link
      to={`/cadastros/pedidos/${item.pedido_id}`}
      className={previa ? 'btn btn-primary' : 'order-abrir'}
    >
      {!previa
        ? 'Abrir pedido'
        : item.robo === 'zurich'
          ? 'Conferir prévia documental'
          : item.robo === 'youse' ? 'Conferir prévia' : 'Abrir o pedido para aprovar'}
    </Link>
  );
}

function FaltaDado({ item, links }: { item: PedidoDoRobo; links: LinksPedido }) {
  const [confirmando, setConfirmando] = useState(false);
  // Função estável: o foco vai para a confirmação só quando ela aparece.
  const focar = useCallback((el: HTMLDivElement | null) => el?.focus(), []);
  const id = item.pedido_id;
  const gerado = links.links[id];
  const erro = links.erros[id];
  const gerando = links.gerandoId === id;

  return (
    <>
      <p className="order-detail">
        <strong>O que falta:</strong> {descreverFaltas(item.faltas)}
      </p>

      {erro ? (
        <div className="alert alert-error" role="alert">
          {erro}
        </div>
      ) : null}

      {confirmando ? (
        <div ref={focar} tabIndex={-1} className="robo-link-confirmacao" role="alert">
          <p>
            Gerar um novo link faz o link anterior deixar de valer. O novo link vale por 7 dias.
            Deseja gerar agora?
          </p>
          <div className="order-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={gerando}
              onClick={() => void links.gerar(id).then(() => setConfirmando(false))}
            >
              {gerando ? 'Gerando…' : 'Confirmar e gerar link'}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={gerando}
              onClick={() => setConfirmando(false)}
            >
              Cancelar
            </button>
          </div>
        </div>
      ) : null}

      {gerado && !confirmando ? (
        <div className="robo-link-gerado" role="status">
          <p className="order-detail">
            {gerado.copiado
              ? 'Link copiado! Ele aparece só agora e o anterior deixou de valer (vale até '
              : 'Não foi possível copiar automaticamente. Copie o link no campo abaixo (vale até '}
            {quando(gerado.expira_em).toLowerCase()}).
          </p>
          <div className="invite-link-box">
            <input
              type="text"
              className="input"
              readOnly
              value={gerado.link}
              aria-label={`Link de completar para ${item.corretora}`}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void links.copiar(id)}
            >
              {gerado.copiado ? 'Link copiado' : 'Copiar link'}
            </button>
          </div>
        </div>
      ) : null}

      <div className="order-actions">
        {!confirmando ? (
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setConfirmando(true)}
          >
            {gerado ? 'Gerar novo link' : 'Gerar link de completar'}
          </button>
        ) : null}
        <AbrirPedido item={item} />
      </div>
    </>
  );
}

function textoPronto(item: PedidoDoRobo, catalogo: Catalogo): string {
  const correndo = item.situacao === 'rodando' || item.situacao === 'na_fila';
  if (correndo && item.preparo_situacao === 'previa_pronta') return 'Envio aprovado em andamento';
  if (item.situacao === 'rodando') {
    return item.robo === 'zurich'
      ? 'Conferindo os documentos agora.'
      : 'Preenchendo o site da seguradora agora.';
  }
  if (item.situacao === 'na_fila') return 'Na fila do robô para preencher a prévia.';
  if (item.campos && item.campos.length > 0) {
    const resumo = item.campos.map((c) => `${c.rotulo}: ${c.problema}`).join('; ');
    return `Última tentativa: ${resumo}. Pronto para tentar de novo.`;
  }
  const falha = falhaPreparo(item, item.robo, catalogo);
  return falha
    ? `Última tentativa: ${falha}. Pronto para tentar de novo.`
    : 'Dados e documentos conferidos. Pronto para preencher a prévia.';
}

function textoEsperando(item: ItemFila): ReactNode {
  if (item.motivo === 'faltam_documentos') return <strong>Cadastrada, faltam documentos.</strong>;
  if (item.motivo === 'envio_indeterminado') {
    return (
      <strong>
        O robô clicou em enviar, mas não confirmou. Confira no site da seguradora.
      </strong>
    );
  }
  if (
    item.motivo === 'envio_sem_reconciliacao' ||
    item.preparo_situacao === 'envio_indeterminado'
  ) {
    return <strong>Confirme com a seguradora se o envio chegou.</strong>;
  }
  return `Atualizado: ${quando(item.desde).toLowerCase()} · Aguardando resposta da seguradora.`;
}

/** Cartão do pedido no pipeline: o texto e as ações mudam conforme a etapa. */
export function CartaoPedido({
  item,
  mostrarRobo,
  catalogo,
  links,
}: {
  item: PedidoDoRobo;
  mostrarRobo: boolean;
  catalogo: Catalogo;
  links: LinksPedido;
}) {
  return (
    <article
      className={`order-card${item.situacao === 'rodando' ? ' order-card-rodando' : ''}`}
    >
      <div className="order-top">
        <h3 className="order-name">{item.corretora}</h3>
        <span className="order-proto">{item.protocolo}</span>
      </div>
      {mostrarRobo ? (
        <span className={`robo-marca robo-cor-${item.robo}`}>{NOME[item.robo]}</span>
      ) : null}
      {item.etapa === 'falta_dado' ? (
        <FaltaDado item={item} links={links} />
      ) : (
        <>
          <p className="order-detail">
            {item.etapa === 'pronto' ? (
              textoPronto(item, catalogo)
            ) : item.etapa === 'previa' ? (
              <>
                <strong>Situação:</strong> Prévia pronta. Atualizado:{' '}
                {quando(item.desde).toLowerCase()}. Nada foi enviado para a seguradora.
              </>
            ) : (
              textoEsperando(item)
            )}
          </p>
          <div className="order-actions">
            <AbrirPedido item={item} />
          </div>
        </>
      )}
    </article>
  );
}
