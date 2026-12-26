import { useId, type ReactNode } from 'react';
import { Link } from '../../router';
import {
  ETAPAS_PEDIDO,
  SEGURADORAS,
  type Cartao,
  type Catalogo,
  type EtapaPedido,
  type LeituraRobo,
  type NomeRobo,
} from './api';
import { ChipSituacao, SeloEstado } from './Chips';
import { LinkPipeline } from './NavegacaoRobos';
import { detalheSituacao, motivoIndisponivel, situacaoDe, type Envio } from './disparo';
import {
  contar,
  ehEtapasValidas,
  ehSeteDiasValido,
  formatarVersaoRobo,
  fraseRodada,
  FUNCAO,
  NOME,
  orientacaoDoCodigo,
  proximaVez,
  quando,
  RESULTADO_RODADA,
  rotuloEtapa,
} from './robosUtils';

export interface CartaoRoboProps {
  cartao: Cartao;
  onDisparar: (robo: NomeRobo) => void;
  leitura?: LeituraRobo;
  envio?: Envio;
  catalogo?: Catalogo;
  gestor?: boolean;
  modo?: 'lista' | 'detalhe' | 'ficha';
  recem?: boolean;
  idTitulo?: string;
  acoesExtras?: ReactNode;
}

function classeTomCartao(cartao: Cartao): string {
  if (cartao.estado === 'parado' || cartao.estado === 'com_erro') return 'robot-card-erro';
  if (cartao.pausado_motivo) return 'robot-card-pausado';
  if (cartao.manutencao || cartao.estado === 'sem_dados') return '';
  return 'robot-card-ok';
}

function classeBotaoEtapa(etapa: EtapaPedido, quantidade: number): string {
  if (quantidade <= 0) return 'stage-btn';
  if (etapa === 'pronto') return 'stage-btn stage-btn-ok';
  if (etapa === 'falta_dado' || etapa === 'previa') return 'stage-btn stage-btn-warn';
  return 'stage-btn';
}

function resumoUltimaRodada(cartao: Cartao, leitura?: LeituraRobo): string {
  const ultimaLista = leitura?.rodadas?.[0];
  if (leitura && leitura.rodadas === null && !cartao.ultima_rodada) {
    return 'Não foi possível carregar as rodadas';
  }
  if (ultimaLista) {
    return `${quando(ultimaLista.terminada_em)} — ${RESULTADO_RODADA[ultimaLista.resultado]} (${fraseRodada(ultimaLista)})`;
  }
  if (cartao.ultima_rodada) {
    return `${quando(cartao.ultima_rodada.terminada_em)} — ${RESULTADO_RODADA[cartao.ultima_rodada.resultado]}`;
  }
  if (cartao.ultima_execucao) {
    return quando(cartao.ultima_execucao);
  }
  return 'Ainda não rodou';
}

/** Falha atual (ou a última, marcada como resolvida) com o que fazer. */
export function CaixaFalha({ cartao, catalogo }: { cartao: Cartao; catalogo: Catalogo }) {
  const ehSeguradora = SEGURADORAS.includes(cartao.robo);
  const ultimoErro = cartao.ultimo_erro;
  const erroResolvido = Boolean(ultimoErro?.resolvida);
  const guiaErro = ultimoErro ? orientacaoDoCodigo(ultimoErro.codigo, cartao.robo, catalogo) : null;
  const quebrado = cartao.estado === 'parado' || cartao.estado === 'com_erro';

  if (cartao.manutencao && cartao.estado !== 'parado') {
    return (
      <div className="robot-fail-box">
        <div className="robot-info-row">{cartao.manutencao}</div>
      </div>
    );
  }
  // Parado, ou com erro que não deixou código (cópia de segurança): não dá para chamar de "sem falha".
  if (quebrado && (!ultimoErro || erroResolvido)) {
    const parado = cartao.estado === 'parado';
    return (
      <div className="robot-fail-box fail-active">
        <div className="robot-fail-title">{parado ? 'Parado' : 'Falhou'}</div>
        <div className="robot-info-row">
          <strong>Por quê:</strong>{' '}
          {parado ? 'Parou de dar sinal.' : 'O robô registrou falha, sem o motivo.'}
        </div>
        <div className="robot-info-row">
          <strong>O que fazer:</strong> Avise o suporte para conferir o serviço.
        </div>
      </div>
    );
  }
  if (!ultimoErro || !guiaErro) {
    return (
      <div className="robot-fail-box">
        <div className="robot-info-row">Sem falha registrada nos últimos 30 dias.</div>
      </div>
    );
  }
  return (
    <div className={`robot-fail-box${!erroResolvido ? ' fail-active' : ''}`}>
      <div className="robot-fail-title">
        Última falha: {quando(ultimoErro.em)}
        {erroResolvido ? ' (resolvida)' : ''}
      </div>
      {cartao.canario_falhas?.length ? (
        <div className="robot-info-row">
          <strong>Falhou em:</strong> {cartao.canario_falhas.map((r) => NOME[r]).join(', ')}
        </div>
      ) : null}
      <div className="robot-info-row">
        <strong>Por quê:</strong> {guiaErro.porque}
      </div>
      <div className="robot-info-row">
        <strong>O que fazer:</strong>{' '}
        {erroResolvido
          ? ehSeguradora
            ? 'Nada agora. O pedido já avançou depois.'
            : 'A rotina rodou bem depois.'
          : guiaErro.oQueFazer}
      </div>
    </div>
  );
}

export function CartaoRobo({
  cartao,
  onDisparar,
  leitura,
  envio,
  catalogo = {},
  gestor = false,
  modo = 'lista',
  recem,
  idTitulo,
  acoesExtras,
}: CartaoRoboProps) {
  const nome = NOME[cartao.robo];
  const ehSeguradora = SEGURADORAS.includes(cartao.robo);
  const situacao = situacaoDe(cartao, leitura, envio, recem);
  const detalhe = detalheSituacao(situacao, cartao, catalogo, leitura, envio);
  const impedimento = motivoIndisponivel(cartao, situacao, gestor, leitura?.fila);
  const versao = formatarVersaoRobo(cartao.versao);
  const idMotivo = useId();

  const etapasValidas = ehEtapasValidas(cartao.etapas) ? cartao.etapas : null;
  const seteDias = ehSeteDiasValido(cartao.sete_dias) ? cartao.sete_dias : null;
  return (
    <article
      className={`robot-card ${classeTomCartao(cartao)}`}
      aria-label={modo === 'detalhe' ? nome : undefined}
    >
      <div className="robot-top">
        <div className="robot-name-wrap">
          {modo === 'detalhe' ? (
            <h1 id="robo-titulo" className="page-title">
              {nome}
            </h1>
          ) : modo === 'ficha' ? (
            <h2 id={idTitulo} className="robot-name">
              {nome}
            </h2>
          ) : (
            <h3 className="robot-name">{nome}</h3>
          )}
          {cartao.manutencao && cartao.estado !== 'parado' ? (
            <SeloEstado tom="neutral" forma="neutro">
              Em manutenção
            </SeloEstado>
          ) : (
            <ChipSituacao situacao={situacao} estado={cartao.estado} />
          )}
          {cartao.pausado_motivo && situacao !== 'pausado' ? (
            <SeloEstado tom="warn" forma="aviso">
              Disparo pausado
            </SeloEstado>
          ) : null}
        </div>

        <div className="robot-badges-wrap">
          {ehSeguradora ? (
            cartao.envio_real === false ? (
              <SeloEstado tom="warn">Envio real desligado</SeloEstado>
            ) : cartao.envio_real === true ? (
              <SeloEstado tom="success">Envio real ativo</SeloEstado>
            ) : (
              <SeloEstado tom="neutral">Envio real não informado</SeloEstado>
            )
          ) : null}
          {ehSeguradora || cartao.versao ? (
            <SeloEstado tom={versao.tom}>{versao.texto}</SeloEstado>
          ) : null}
        </div>
      </div>

      <p className="robot-desc">{FUNCAO[cartao.robo]}</p>

      {ehSeguradora ? (
        etapasValidas ? (
          <div className="stages-grid" role="group" aria-label={`Pedidos por etapa em ${nome}`}>
            {ETAPAS_PEDIDO.map((etapa) => {
              const total = etapasValidas[etapa];
              return (
                <LinkPipeline
                  key={etapa}
                  robo={cartao.robo}
                  etapa={etapa}
                  className={classeBotaoEtapa(etapa, total)}
                >
                  <span className="stage-num">{total}</span>
                  <span className="stage-lbl">{rotuloEtapa(cartao.robo, etapa)}</span>
                  <span className="stage-hint">Ver pedidos</span>
                </LinkPipeline>
              );
            })}
          </div>
        ) : (
          <div className="alert alert-error" role="alert">
            Não foi possível carregar as etapas dos pedidos deste robô.
          </div>
        )
      ) : null}

      <div className="robot-info-box">
        <div className="robot-info-row">
          <strong>Última rodada:</strong> {resumoUltimaRodada(cartao, leitura)}
        </div>
        {ehSeguradora ? (
          <>
            <div className="robot-info-row">
              <strong>Última prévia pronta:</strong>{' '}
              {cartao.ultima_previa_em ? quando(cartao.ultima_previa_em) : 'nenhuma ainda'}
            </div>
            <div className="robot-info-row">
              <strong>Últimos 7 dias:</strong>{' '}
              {seteDias
                ? `${contar(seteDias.preparados, 'preparado', 'preparados')} · ${contar(seteDias.enviados, 'enviado', 'enviados')} · ${contar(seteDias.falhas, 'falha', 'falhas')}`
                : 'dados indisponíveis no momento'}
            </div>
          </>
        ) : null}
        <div className="robot-info-row">
          <strong>Próxima vez:</strong>{' '}
          {ehSeguradora ? 'Sem horário fixo: roda quando um pedido é disparado' : proximaVez(cartao)}
        </div>
      </div>

      <CaixaFalha cartao={cartao} catalogo={catalogo} />

      {detalhe && (envio?.mensagem || (envio?.recusados.length ?? 0) > 0) ? (
        <p className="robo-feedback-disparo" role={envio?.mensagem ? 'alert' : 'status'}>
          {detalhe}
        </p>
      ) : null}

      <div className="robot-actions">
        <div className="robot-actions-btns">
          <button
            type="button"
            className="btn btn-primary"
            aria-label={modo !== 'detalhe' ? `Disparar ${nome}` : undefined}
            aria-describedby={impedimento ? idMotivo : undefined}
            disabled={Boolean(impedimento)}
            onClick={() => onDisparar(cartao.robo)}
          >
            Disparar
          </button>
          {modo !== 'detalhe' ? (
            <Link
              to={`/robos/${cartao.robo}`}
              className="btn btn-secondary"
              aria-label={`Ver robô ${nome}`}
            >
              Ver robô
            </Link>
          ) : null}
          {acoesExtras}
        </div>
        {impedimento ? (
          <span id={idMotivo} className="disabled-reason">
            {impedimento}
          </span>
        ) : null}
      </div>
    </article>
  );
}
