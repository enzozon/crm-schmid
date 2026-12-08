import { useEffect, useState } from 'react';
import { ApiError } from '../../api/client';
import { formatarDataHora } from '../../utils/documentos';
import { listarExtracoes, revisarExtracao, type ExtracaoIA } from './api';

// Spec 017h: a IA só confere; nada é preenchido sem revisão humana.
const ROTULO_CAMPO: Record<string, string> = {
  banco_codigo: 'Banco',
  agencia: 'Agência',
  conta: 'Conta',
  digito: 'Dígito',
  pix_chave: 'Chave PIX',
  whatsapp: 'WhatsApp',
  inscricao_municipal: 'Inscrição municipal',
  im_emitida_em: 'IM emitida em',
  socio: 'Sócio',
  responsavel_tecnico: 'Responsável técnico',
  validade_documento: 'Validade do documento',
};

const MOTIVO_DIVERGENCIA: Record<ExtracaoIA['divergencias'][number]['motivo'], string> = {
  diferente: 'Diferente do digitado',
  antiga: 'Emitida há mais de 180 dias',
  vencido: 'Vencido',
  ilegivel: 'Data ilegível',
};

const SITUACAO: Record<ExtracaoIA['situacao'], { label: string; cls: string }> = {
  processando: { label: 'Processando', cls: 'badge badge-warn' },
  concluida: { label: 'Concluída', cls: 'badge badge-success' },
  revisao_manual: { label: 'Revisão manual', cls: 'badge badge-warn' },
  erro: { label: 'Falhou', cls: 'badge badge-error' },
};

const MOTIVO_MANUAL: Record<NonNullable<ExtracaoIA['motivo']>, string> = {
  arquivo: 'Arquivo indisponível',
  teto: 'orçamento mensal da IA esgotado',
  esquema: 'resposta fora do formato esperado',
  recusa: 'o modelo recusou o documento',
  api: 'falha na chamada; será tentada de novo',
};

const PCT = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 0 });

export function ConferenciaIA({
  pedidoId,
  onUnauthorized,
}: {
  pedidoId: string;
  onUnauthorized: () => void;
}) {
  const [extracoes, setExtracoes] = useState<ExtracaoIA[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    listarExtracoes(pedidoId, controller.signal)
      .then((lista) => {
        if (active) setExtracoes(lista);
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setErro('Não foi possível carregar a conferência por IA.');
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [pedidoId, onUnauthorized]);

  async function marcarRevisado(id: string) {
    setSalvando(id);
    setErro(null);
    try {
      const atualizada = await revisarExtracao(id);
      setExtracoes((lista) => lista?.map((e) => (e.id === id ? atualizada : e)) ?? null);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setErro('Não foi possível marcar como revisado.');
    } finally {
      setSalvando(null);
    }
  }

  return (
    <section className="surface-card" aria-labelledby="sec-ia">
      <h2 id="sec-ia" className="surface-card-title">
        Conferência por IA
      </h2>
      {erro ? (
        <div className="alert alert-error" role="alert">
          {erro}
        </div>
      ) : null}
      {extracoes === null && !erro ? (
        <p className="surface-card-desc" role="status">
          Carregando conferência…
        </p>
      ) : null}
      {extracoes?.length === 0 ? (
        <p className="surface-card-desc">Nenhum documento conferido pela IA ainda.</p>
      ) : null}
      {extracoes?.map((ext) => {
        const divergentes = new Map(ext.divergencias.map((d) => [d.campo, d.motivo]));
        return (
          <article key={ext.id} aria-label={`Conferência de ${ext.tipo}`}>
            <p>
              <strong>{ext.tipo}</strong>{' '}
              <span className={SITUACAO[ext.situacao].cls}>{SITUACAO[ext.situacao].label}</span>
              {ext.motivo ? (
                <span className="cad-sub"> · {MOTIVO_MANUAL[ext.motivo]}</span>
              ) : null}
            </p>
            {ext.campos.length > 0 ? (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th scope="col">Campo</th>
                      <th scope="col">Valor lido</th>
                      <th scope="col">Confiança</th>
                      <th scope="col">Trecho</th>
                      <th scope="col">Conferência</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ext.campos.map((c, i) => {
                      const motivo = divergentes.get(c.campo);
                      return (
                        <tr key={`${c.campo}-${i}`} data-divergente={motivo ? 'sim' : undefined}>
                          <th scope="row">{ROTULO_CAMPO[c.campo] ?? c.campo}</th>
                          <td>{c.valor}</td>
                          <td>{PCT.format(c.confianca)}</td>
                          <td className="cad-sub">{c.trecho}</td>
                          <td>
                            {motivo ? (
                              <span className="badge badge-error">
                                Diverge · {MOTIVO_DIVERGENCIA[motivo]}
                              </span>
                            ) : c.verificado ? (
                              <span className="badge badge-success">Confere</span>
                            ) : (
                              <span>Sem comparação</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : null}
            {ext.revisado_em ? (
              <p className="cad-sub">
                Revisado por {ext.revisado_por_nome ?? '—'} em {formatarDataHora(ext.revisado_em)}
              </p>
            ) : ext.situacao !== 'processando' ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={salvando !== null}
                onClick={() => void marcarRevisado(ext.id)}
              >
                {salvando === ext.id ? 'Salvando…' : 'Marcar revisado'}
              </button>
            ) : null}
          </article>
        );
      })}
    </section>
  );
}
