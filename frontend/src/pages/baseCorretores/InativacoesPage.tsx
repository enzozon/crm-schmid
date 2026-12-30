import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import {
  decidirInativacao,
  formatarErroFila,
  listInativacoes,
  type InativacaoDecisao,
  type SolicitacaoInativacao,
  type StatusInativacao,
} from '../../api/baseCorretores';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { BaseCorretoresSubnav } from '../../components/baseCorretores/BaseCorretoresSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { notificarInativacoesAtualizadas } from '../../hooks/useInativacoesPendentes';
import { useRouter } from '../../router';
import './baseCorretores.css';

const FILTROS: readonly [StatusInativacao, string][] = [
  ['pendente', 'Pendentes'],
  ['aprovada', 'Aprovadas'],
  ['rejeitada', 'Recusadas'],
];

const data = (iso: string) => iso.slice(0, 10).split('-').reverse().join('/');
const dataHora = (iso: string) =>
  new Intl.DateTimeFormat('pt-BR', { timeZone: 'America/Sao_Paulo', dateStyle: 'short', timeStyle: 'short' }).format(
    new Date(iso),
  );

interface Alvo {
  item: SolicitacaoInativacao;
  decisao: InativacaoDecisao['decisao'];
}

/** Solicitações de inativação (spec 011): todo papel interno lê; só o gestor decide. */
export function InativacoesPage() {
  useDocumentTitle('Inativações · Base de Corretores');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const isGestor = user?.papel === 'gestor';
  const [status, setStatus] = useState<StatusInativacao>('pendente');
  const [itens, setItens] = useState<SolicitacaoInativacao[] | null>(null);
  const [erro, setErro] = useState(false);
  const [reload, setReload] = useState(0);
  const [alvo, setAlvo] = useState<Alvo | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);

  const sair = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const c = new AbortController();
    listInativacoes(status, c.signal)
      .then((lista) => {
        setItens(lista);
        setErro(false);
      })
      .catch((e: unknown) => {
        if (c.signal.aborted) return;
        if (e instanceof ApiError && e.status === 401) return sair();
        setErro(true);
      });
    return () => c.abort();
  }, [status, reload, sair]);

  const pendentes = status === 'pendente';

  return (
    <AppShell sectionTitle="Inativações" wide>
      <div className="base-nova">
      <div className="page-header base-page-header">
        <div>
          <h1 className="page-title">Inativações</h1>
          <p className="page-desc">
            Pedidos para inativar corretoras. A corretora só muda para inativa quando o gestor aprova.
          </p>
        </div>
      </div>

      <BaseCorretoresSubnav />

      {!isGestor ? (
        <div className="alert alert-warn" role="status" style={{ marginBottom: 14 }}>
          {IconAlert}
          <span>Modo somente leitura: apenas gestores decidem as solicitações.</span>
        </div>
      ) : null}
      {aviso ? (
        <div className="alert alert-success" role="status" style={{ marginBottom: 14 }}>
          <span>{aviso}</span>
        </div>
      ) : null}

      <div className="chip-bar" role="group" aria-label="Filtrar por situação">
        {FILTROS.map(([valor, rotulo]) => (
          <button
            key={valor}
            type="button"
            className="chip"
            aria-pressed={status === valor}
            onClick={() => {
              if (valor === status) return;
              setItens(null);
              setErro(false);
              setAviso(null);
              setStatus(valor);
            }}
          >
            {rotulo}
          </button>
        ))}
      </div>

      {erro ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>Não foi possível carregar as solicitações.</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setReload((k) => k + 1)}>
            Tentar novamente
          </button>
        </div>
      ) : (
        <div className="table-wrap">
          {itens === null ? (
            <div className="empty-state" role="status" aria-live="polite">
              <p className="empty-desc">Carregando solicitações…</p>
            </div>
          ) : itens.length === 0 ? (
            <div className="empty-state">
              <h2 className="empty-title">Nenhuma solicitação</h2>
              <p className="empty-desc">Não há solicitações nesta situação.</p>
            </div>
          ) : (
            <div className="table-scroll">
              <table role="table" className="data-table tabela-bloco-movel">
                <thead role="rowgroup">
                  <tr role="row">
                    <th role="columnheader" scope="col">Corretora</th>
                    <th role="columnheader" scope="col">Motivo do pedido</th>
                    <th role="columnheader" scope="col">Pedido em</th>
                    <th role="columnheader" scope="col">Pedido por</th>
                    <th role="columnheader" scope="col" className={pendentes ? 'col-acoes' : undefined}>
                      {pendentes ? <span className="sr-only">Ações</span> : 'Decisão'}
                    </th>
                  </tr>
                </thead>
                <tbody role="rowgroup">
                  {itens.map((i) => (
                    <tr role="row" key={i.id}>
                      <td role="cell" data-rotulo="Corretora">{i.corretor_nome}</td>
                      <td role="cell" data-rotulo="Motivo">
                        {i.motivo}
                        {i.seguradoras.length > 0 ? ` (${i.seguradoras.join(', ')})` : ''}
                      </td>
                      <td role="cell" data-rotulo="Pedido em" className="tabular">{data(i.data_pedido)}</td>
                      <td role="cell" data-rotulo="Pedido por">{i.criado_por_nome ?? '—'}</td>
                      <td
                        role="cell"
                        data-rotulo={pendentes ? undefined : 'Decisão'}
                        className={pendentes ? 'col-acoes bloco-acoes' : undefined}
                      >
                        {!pendentes ? (
                          <>
                            {i.decidido_por_nome ?? '—'}
                            {i.decidido_em ? `, ${dataHora(i.decidido_em)}` : ''}
                            {i.motivo_decisao ? `: ${i.motivo_decisao}` : ''}
                          </>
                        ) : isGestor ? (
                          <div className="row-actions" style={{ gap: 8 }}>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              aria-label={`Aprovar ${i.corretor_nome}`}
                              onClick={() => setAlvo({ item: i, decisao: 'aprovada' })}
                            >
                              Aprovar
                            </button>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              aria-label={`Recusar ${i.corretor_nome}`}
                              onClick={() => setAlvo({ item: i, decisao: 'rejeitada' })}
                            >
                              Recusar
                            </button>
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      </div>

      {alvo ? (
        <DecisaoDialog
          alvo={alvo}
          onClose={() => setAlvo(null)}
          onUnauthorized={sair}
          onSalvo={() => {
            setAlvo(null);
            setAviso(alvo.decisao === 'aprovada' ? 'Inativação aprovada.' : 'Solicitação recusada.');
            setReload((k) => k + 1);
            notificarInativacoesAtualizadas();
          }}
        />
      ) : null}
    </AppShell>
  );
}

function DecisaoDialog({
  alvo: { item, decisao },
  onClose,
  onSalvo,
  onUnauthorized,
}: {
  alvo: Alvo;
  onClose: () => void;
  onSalvo: () => void;
  onUnauthorized: () => void;
}) {
  const formId = useId();
  const recusa = decisao === 'rejeitada';
  const [motivo, setMotivo] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    if (recusa && !motivo.trim()) return setErro('Informe o motivo da recusa.');
    setErro(null);
    setEnviando(true);
    try {
      await decidirInativacao(item.id, { decisao, motivo: motivo.trim() || null });
      onSalvo();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return onUnauthorized();
      setErro(formatarErroFila(err instanceof ApiError ? err.detail : undefined, 'Não foi possível concluir.'));
    } finally {
      setEnviando(false);
    }
  };

  return (
    <ModalDialog
      open
      title={`${recusa ? 'Recusar' : 'Aprovar'} inativação de ${item.corretor_nome}`}
      description={
        recusa
          ? 'A corretora continua na etapa atual. A decisão é final.'
          : 'A corretora passa para a etapa inativa. A decisão é final.'
      }
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancelar
          </button>
          <button type="submit" form={formId} className="btn btn-primary" disabled={enviando}>
            {enviando ? 'Salvando…' : recusa ? 'Confirmar recusa' : 'Confirmar aprovação'}
          </button>
        </>
      }
    >
      <form id={formId} className="form-stack" onSubmit={(e) => void enviar(e)} noValidate>
        <label className="field">
          <span className="field-label">{recusa ? 'Motivo da recusa' : 'Observação (opcional)'}</span>
          <textarea className="textarea" maxLength={500} value={motivo} onChange={(e) => setMotivo(e.target.value)} />
        </label>
        {erro ? (
          <p className="field-error" role="alert">
            {erro}
          </p>
        ) : null}
      </form>
    </ModalDialog>
  );
}
