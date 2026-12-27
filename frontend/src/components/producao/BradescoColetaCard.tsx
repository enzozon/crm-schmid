import { useEffect, useId, useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import type { FonteProducao } from '../../api/producao';
import { formatarData, formatarDataHora } from '../../utils/documentos';
import { FONTE_LABEL, formatarInteiro } from '../../utils/producaoFormat';
import { IconAlert, IconCheck, IconWarning } from '../Icons';
import {
  getUltimaColetaBradesco,
  pedirColetaBradesco,
  type ColetaBradesco,
  type ResumoFonteColeta,
  type SituacaoColeta,
  type SituacaoResumoFonte,
} from './coletasBradesco';

const POLL_INTERVAL_MS = 15_000;

const SITUACAO_COLETA_LABEL: Record<SituacaoColeta, string> = {
  pendente: 'Pendente',
  rodando: 'Em andamento',
  concluida: 'Concluída',
  parcial: 'Parcial',
  precisa_login: 'Precisa de login',
  manutencao: 'Em manutenção',
  erro: 'Erro',
};

const SITUACAO_COLETA_BADGE: Record<SituacaoColeta, string> = {
  pendente: 'badge badge-warn',
  rodando: 'badge',
  concluida: 'badge badge-success',
  parcial: 'badge badge-warn',
  precisa_login: 'badge badge-warn',
  manutencao: 'badge badge-neutral',
  erro: 'badge badge-error',
};

const SITUACAO_RESUMO_LABEL: Record<SituacaoResumoFonte, string> = {
  publicada: 'Publicada',
  previa: 'Prévia',
  sem_novidade: 'Sem novidade',
  erro: 'Erro',
};

const SITUACAO_RESUMO_BADGE: Record<SituacaoResumoFonte, string> = {
  publicada: 'badge badge-success',
  previa: 'badge badge-warn',
  sem_novidade: 'badge badge-neutral',
  erro: 'badge badge-error',
};

interface ResumoLinha {
  chave: string;
  fonteLabel: string;
  referencia: string | null;
  situacao: SituacaoResumoFonte;
  corretoras: number | null;
  linhas: number | null;
  parcelas: number | null;
  pendencias: number | null;
}

function isFonteConhecida(valor: string): valor is FonteProducao {
  return valor in FONTE_LABEL;
}

function normalizarResumo(resumo: ColetaBradesco['resumo']): ResumoLinha[] {
  if (!resumo) return [];
  const saida: ResumoLinha[] = [];
  for (const [fonteKey, valor] of Object.entries(resumo)) {
    if (typeof valor === 'string') continue; // aviso do Mapa, mostrado acima da tabela
    const lista: ResumoFonteColeta[] = Array.isArray(valor) ? valor : [valor];
    lista.forEach((item, index) => {
      const fonteCodigo = item.fonte ?? (isFonteConhecida(fonteKey) ? fonteKey : null);
      const fonteLabel = fonteCodigo ? FONTE_LABEL[fonteCodigo] : fonteKey;
      saida.push({
        chave: `${fonteKey}-${item.referencia ?? 'sem-ref'}-${index}`,
        fonteLabel,
        referencia: item.referencia ?? null,
        situacao: item.situacao,
        corretoras: item.corretoras ?? null,
        linhas: item.linhas ?? null,
        parcelas: item.parcelas ?? null,
        pendencias: item.pendencias ?? null,
      });
    });
  }
  return saida;
}

function descreverMomento(coleta: ColetaBradesco): string | null {
  if (coleta.situacao === 'concluida' && coleta.concluido_em) {
    return `Concluída em ${formatarDataHora(coleta.concluido_em)}`;
  }
  if (['precisa_login', 'manutencao', 'erro', 'parcial'].includes(coleta.situacao) && coleta.concluido_em) {
    return `Finalizada em ${formatarDataHora(coleta.concluido_em)}`;
  }
  if (coleta.situacao === 'rodando' && coleta.iniciado_em) {
    return `Iniciada em ${formatarDataHora(coleta.iniciado_em)}`;
  }
  if (coleta.criado_em) {
    return `Solicitada em ${formatarDataHora(coleta.criado_em)}`;
  }
  if (coleta.iniciado_em) {
    return `Iniciada em ${formatarDataHora(coleta.iniciado_em)}`;
  }
  if (coleta.concluido_em) {
    return `Atualizada em ${formatarDataHora(coleta.concluido_em)}`;
  }
  return null;
}

function textoManutencao(resumo: ColetaBradesco['resumo']): string {
  const ate = resumo?.manutencao_ate; // AAAA-MM-DD
  const fim = typeof ate === 'string' ? ` até ${ate.slice(8, 10)}/${ate.slice(5, 7)}` : '';
  return `Bradesco em manutenção${fim}`;
}

function pluralizar(quantidade: number, singular: string, plural: string): string {
  return `${formatarInteiro(quantidade)} ${quantidade === 1 ? singular : plural}`;
}

export interface BradescoColetaCardProps {
  canSolicitar: boolean;
  onUnauthorized: () => void;
  onStatusLive?: (mensagem: string) => void;
}

export function BradescoColetaCard({
  canSolicitar,
  onUnauthorized,
  onStatusLive,
}: BradescoColetaCardProps) {
  const headingId = useId();
  const [coleta, setColeta] = useState<ColetaBradesco | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erroCarregar, setErroCarregar] = useState<string | null>(null);
  const [solicitando, setSolicitando] = useState(false);
  const [avisoPedido, setAvisoPedido] = useState<string | null>(null);
  const [erroPedido, setErroPedido] = useState<string | null>(null);
  const [reloadSeq, setReloadSeq] = useState(0);
  const loadControllerRef = useRef<AbortController | null>(null);

  const emAndamento = coleta?.situacao === 'pendente' || coleta?.situacao === 'rodando';

  useEffect(() => {
    const controller = new AbortController();
    loadControllerRef.current = controller;

    void getUltimaColetaBradesco(controller.signal)
      .then((ultima) => {
        if (controller.signal.aborted) return;
        setColeta(ultima);
        setErroCarregar(null);
        if (ultima && ultima.situacao !== 'pendente' && ultima.situacao !== 'rodando') {
          setAvisoPedido(null);
        }
      })
      .catch((error: unknown) => {
        if (
          (error instanceof DOMException && error.name === 'AbortError') ||
          controller.signal.aborted
        ) {
          return;
        }
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        const msg =
          error instanceof ApiError
            ? (error.detail ?? 'Não foi possível consultar a última coleta do Bradesco.')
            : 'Não foi possível consultar a última coleta do Bradesco.';
        setErroCarregar(msg);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setCarregando(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [onUnauthorized, reloadSeq]);

  const handleRecarregar = () => {
    setCarregando(true);
    setErroCarregar(null);
    setReloadSeq((seq) => seq + 1);
  };

  useEffect(() => {
    if (!emAndamento) return;

    let active = true;
    let pollController: AbortController | null = null;
    let inFlight = false;

    const timer = window.setInterval(() => {
      if (!active || inFlight) return;
      inFlight = true;
      pollController = new AbortController();

      void getUltimaColetaBradesco(pollController.signal)
        .then((ultima) => {
          if (!active) return;
          setColeta(ultima);
          setErroCarregar(null);
          if (ultima && ultima.situacao !== 'pendente' && ultima.situacao !== 'rodando') {
            setAvisoPedido(null);
            onStatusLive?.(
              `Coleta do Bradesco atualizada: ${SITUACAO_COLETA_LABEL[ultima.situacao]}.`,
            );
          }
        })
        .catch((error: unknown) => {
          if (!active) return;
          if (error instanceof DOMException && error.name === 'AbortError') return;
          if (error instanceof ApiError && error.status === 401) {
            onUnauthorized();
          }
        })
        .finally(() => {
          inFlight = false;
        });
    }, POLL_INTERVAL_MS);

    return () => {
      active = false;
      window.clearInterval(timer);
      pollController?.abort();
    };
  }, [emAndamento, onStatusLive, onUnauthorized]);

  const handleSolicitar = async () => {
    if (!canSolicitar || solicitando || emAndamento) return;
    loadControllerRef.current?.abort();
    setCarregando(false);
    setSolicitando(true);
    setErroPedido(null);
    setAvisoPedido(null);

    try {
      const resultado = await pedirColetaBradesco();
      setColeta(resultado.coleta);
      setErroCarregar(null);
      const mensagem = resultado.jaExistia
        ? 'Atualização do Bradesco já foi solicitada e está na fila.'
        : 'Solicitação registrada. A coleta iniciará em até 2 minutos.';
      setAvisoPedido(mensagem);
      onStatusLive?.(mensagem);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      const msg =
        error instanceof ApiError
          ? (error.detail ?? 'Não foi possível solicitar a atualização do Bradesco.')
          : 'Não foi possível solicitar a atualização do Bradesco.';
      setErroPedido(msg);
    } finally {
      setSolicitando(false);
    }
  };

  const itensResumo = coleta ? normalizarResumo(coleta.resumo) : [];
  const momentoTexto = coleta ? descreverMomento(coleta) : null;
  const origemTexto = coleta
    ? coleta.pedido_por_nome
      ? `Pedido por ${coleta.pedido_por_nome}`
      : 'Agenda automática'
    : null;

  return (
    <section className="chart-card col-12" aria-labelledby={headingId}>
      <div className="chart-card-head">
        <div>
          <h2 id={headingId} className="chart-card-title">
            Bradesco
          </h2>
          <p className="chart-card-sub">
            Atualização automática do Mapa de Produção e do Prêmio Aceito a partir do portal
            Bradesco.
          </p>
        </div>

        {canSolicitar ? (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={solicitando || emAndamento}
            aria-busy={solicitando}
            onClick={() => void handleSolicitar()}
          >
            {solicitando ? 'Solicitando…' : 'Atualizar do Bradesco agora'}
          </button>
        ) : null}
      </div>

      {carregando ? (
        <p className="chart-note" role="status">
          Carregando última coleta do Bradesco…
        </p>
      ) : erroCarregar && !coleta ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>{erroCarregar}</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleRecarregar}
          >
            Tentar novamente
          </button>
        </div>
      ) : !coleta ? (
        <p className="chart-note">
          Nenhuma coleta registrada ainda. A rotina automática roda em dias úteis às 09:00 e 14:00 e, do dia 28 ao dia 5, também no fim de semana e às 18:30.
        </p>
      ) : (
        <>
          <div className="row-actions">
            <span className={SITUACAO_COLETA_BADGE[coleta.situacao]}>
              {coleta.situacao === 'concluida'
                ? IconCheck
                : coleta.situacao === 'precisa_login' || coleta.situacao === 'parcial'
                  ? IconWarning
                  : coleta.situacao === 'erro'
                    ? IconAlert
                    : null}
              <span>{SITUACAO_COLETA_LABEL[coleta.situacao]}</span>
            </span>
            {momentoTexto ? <span className="chart-note">{momentoTexto}</span> : null}
            {origemTexto ? <span className="chart-note">· {origemTexto}</span> : null}
          </div>

          {coleta.situacao === 'precisa_login' ? (
            <div className="alert alert-warn" role="status">
              {IconWarning}
              <span>Entre no portal Bradesco no Chrome do escritório</span>
            </div>
          ) : null}

          {coleta.situacao === 'manutencao' ? (
            <div className="alert" role="status">
              <span>{textoManutencao(coleta.resumo)}</span>
            </div>
          ) : null}

          {coleta.resumo?.mapa === 'sem_dados' || coleta.resumo?.mapa === 'erro' ? (
            <div className="alert alert-warn" role="status">
              {IconWarning}
              <span>
                {coleta.resumo.mapa === 'sem_dados'
                  ? 'O Mapa de Produção estava sem dados no portal e não foi importado.'
                  : 'O Mapa de Produção falhou e não foi importado.'}
              </span>
            </div>
          ) : null}

          {coleta.resumo?.pa === 'erro' ? (
            <div className="alert alert-warn" role="status">
              {IconWarning}
              <span>O Prêmio Aceito falhou nesta coleta.</span>
            </div>
          ) : null}
          {coleta.situacao === 'erro' ? (
            <div className="alert alert-error" role="alert">
              {IconAlert}
              <span>
                A última coleta não foi concluída. Tente atualizar novamente ou importe os arquivos
                manualmente.
              </span>
            </div>
          ) : null}

          {coleta.situacao === 'pendente' ? (
            <p className="chart-note">
              Pedido na fila. O coletor verifica novos pedidos a cada 2 minutos e esta tela atualiza
              automaticamente.
            </p>
          ) : coleta.situacao === 'rodando' ? (
            <p className="chart-note">
              Coleta em andamento no portal Bradesco. Esta tela atualiza automaticamente a cada 15
              segundos.
            </p>
          ) : null}
        </>
      )}

      {avisoPedido ? (
        <div className="alert" role="status">
          {IconCheck}
          <span>{avisoPedido}</span>
        </div>
      ) : null}

      {erroPedido ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{erroPedido}</span>
        </div>
      ) : null}

      {itensResumo.length > 0 ? (
        <div className="table-wrap">
          <table className="data-table" style={{ minWidth: 0 }}>
            <thead>
              <tr>
                <th scope="col">Fonte</th>
                <th scope="col">Referência</th>
                <th scope="col">Situação</th>
                <th scope="col">Contagens</th>
              </tr>
            </thead>
            <tbody>
              {itensResumo.map((item) => {
                const mostrarLinhas =
                  item.linhas !== null && (item.linhas > 0 || !item.parcelas);
                const mostrarParcelas = item.parcelas !== null && item.parcelas > 0;
                const mostrarPendencias = item.pendencias !== null && item.pendencias > 0;
                const temContagem =
                  item.corretoras !== null ||
                  mostrarLinhas ||
                  mostrarParcelas ||
                  mostrarPendencias;

                return (
                  <tr key={item.chave}>
                    <td>
                      <strong>{item.fonteLabel}</strong>
                    </td>
                    <td>{item.referencia ? formatarData(item.referencia) : '—'}</td>
                    <td>
                      <span className={SITUACAO_RESUMO_BADGE[item.situacao]}>
                        {SITUACAO_RESUMO_LABEL[item.situacao]}
                      </span>
                    </td>
                    <td>
                      {temContagem ? (
                        <div className="row-actions">
                          {item.corretoras !== null ? (
                            <span className="badge badge-neutral">
                              {pluralizar(item.corretoras, 'corretora', 'corretoras')}
                            </span>
                          ) : null}
                          {mostrarLinhas && item.linhas !== null ? (
                            <span className="badge badge-neutral">
                              {pluralizar(item.linhas, 'linha', 'linhas')}
                            </span>
                          ) : null}
                          {mostrarParcelas && item.parcelas !== null ? (
                            <span className="badge badge-neutral">
                              {pluralizar(item.parcelas, 'parcela', 'parcelas')}
                            </span>
                          ) : null}
                          {mostrarPendencias && item.pendencias !== null ? (
                            <span className="badge badge-warn">
                              {pluralizar(item.pendencias, 'pendência', 'pendências')}
                            </span>
                          ) : null}
                        </div>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
