import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { useAcessoMetas } from '../metas/api';
import {
  ACAO_LABEL,
  aceitarFechamento,
  baixarExportacao,
  corrigir,
  dataBR,
  duracao,
  enviarFechamento,
  hojeSP,
  hora,
  isoParaLocal,
  lerBanco,
  lerPresenca,
  listarFechamentos,
  listarParticipantes,
  localParaIso,
  marcar,
  proximaAcao,
  type Banco,
  type Fechamento,
  type Jornada,
  type Participante,
  type Presenca,
} from './api';

type Estado = 'carregando' | 'ok' | 'sem-acesso' | 'erro';

interface Dados {
  presenca: Presenca;
  banco: Banco;
  fechamentos: Fechamento[];
}

function mensagem(e: unknown): string {
  if (e instanceof ApiError) return e.detail ?? e.message;
  return 'Não foi possível concluir. Tente de novo.';
}

/** Mês anterior em YYYY-MM (espelho só sai depois do fim do mês). */
function mesAnterior(hoje: string): string {
  const [a, m] = hoje.split('-').map(Number) as [number, number];
  return m === 1 ? `${a - 1}-12` : `${a}-${String(m - 1).padStart(2, '0')}`;
}

/** Início do período: dia 1 do mês, ou ontem no dia 1 (jornada aberta desde a véspera). */
function inicioPeriodo(hoje: string): string {
  if (!hoje.endsWith('-01')) return `${hoje.slice(0, 8)}01`;
  const d = new Date(`${hoje}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - 1);
  return d.toISOString().slice(0, 10);
}

export function PontoPage() {
  useDocumentTitle('Ponto');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const hoje = hojeSP();

  const [participantes, setParticipantes] = useState<Participante[] | null>(null);
  const { editor } = useAcessoMetas(user?.id ?? null);
  const [membro, setMembro] = useState<string | null>(null);
  const [estado, setEstado] = useState<Estado>('carregando');
  const [dados, setDados] = useState<Dados | null>(null);
  const [reload, setReload] = useState(0);
  const [aviso, setAviso] = useState<{ tipo: 'ok' | 'erro'; texto: string } | null>(null);

  const sair = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const tratarErro = useCallback(
    (e: unknown) => {
      if (e instanceof DOMException && e.name === 'AbortError') return;
      if (e instanceof ApiError && e.status === 401) return sair();
      setEstado(e instanceof ApiError && (e.status === 403 || e.status === 404) ? 'sem-acesso' : 'erro');
    },
    [sair],
  );

  // Participantes: o editor recebe a equipe (inclusive ex-participantes); os demais, só a si.
  useEffect(() => {
    const c = new AbortController();
    listarParticipantes(c.signal)
      .then((l) => {
        setParticipantes(l);
        if (l.length === 0) setEstado('sem-acesso');
      })
      .catch(tratarErro);
    return () => c.abort();
  }, [tratarErro]);

  const souParticipante = participantes?.some((p) => p.membro_id === user?.id) ?? false;
  // Editor que não participa do ponto começa no primeiro participante da lista.
  const membroSelecionado = membro ?? (souParticipante ? (user?.id ?? null) : (participantes?.[0]?.membro_id ?? null));
  const alvo = membroSelecionado && membroSelecionado !== user?.id ? membroSelecionado : null;
  const proprio = alvo === null;

  useEffect(() => {
    if (!participantes || participantes.length === 0) return;
    const c = new AbortController();
    Promise.all([
      lerPresenca(alvo, inicioPeriodo(hoje), hoje, c.signal),
      lerBanco(alvo, c.signal),
      listarFechamentos(alvo, c.signal),
    ])
      .then(([presenca, banco, fechamentos]) => {
        setDados({ presenca, banco, fechamentos });
        setEstado('ok');
      })
      .catch(tratarErro);
    return () => c.abort();
  }, [participantes, alvo, hoje, reload, tratarErro]);

  const recarregar = () => setReload((k) => k + 1);


  return (
    <AppShell sectionTitle="Ponto" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Ponto</h1>
          <p className="page-desc">
            Batidas do dia, banco de horas semanal (meta de 42 h) e espelho mensal para aceite.
          </p>
        </div>
        {editor && participantes ? (
          <label className="field" style={{ minWidth: 240 }}>
            <span className="field-label">Participante</span>
            <select
              className="select"
              value={membroSelecionado ?? ''}
              onChange={(e) => {
                setMembro(e.target.value);
                setEstado('carregando');
                setAviso(null);
              }}
            >
              {participantes.map((p) => (
                <option key={p.membro_id} value={p.membro_id}>
                  {p.nome}
                  {p.ativo ? '' : ' (ex-participante)'}
                  {p.pendentes > 0 ? ` · ${p.pendentes} pendente(s)` : ''}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </div>

      {aviso ? (
        <div className={aviso.tipo === 'ok' ? 'alert alert-success' : 'alert alert-error'} role="alert">
          {aviso.tipo === 'erro' ? IconAlert : null}
          <span>{aviso.texto}</span>
        </div>
      ) : null}

      {estado === 'sem-acesso' ? (
        <div className="empty-state">
          <h2 className="empty-title">Sem acesso ao ponto</h2>
          <p className="empty-desc">Você não participa do controle de ponto. Fale com o editor de metas e ponto.</p>
        </div>
      ) : estado === 'erro' ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>Não foi possível carregar o ponto.</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setEstado('carregando');
              recarregar();
            }}
          >
            Tentar novamente
          </button>
        </div>
      ) : estado === 'carregando' || !dados ? (
        <div className="empty-state" role="status" aria-live="polite">
          <p className="empty-desc">Carregando ponto…</p>
        </div>
      ) : (
        <>
          {proprio ? (
            <BaterPonto
              jornadas={dados.presenca.jornadas}
              hoje={hoje}
              onFeito={(texto) => {
                setAviso({ tipo: 'ok', texto });
                recarregar();
              }}
              onErro={(e) => (e instanceof ApiError && e.status === 401 ? sair() : setAviso({ tipo: 'erro', texto: mensagem(e) }))}
            />
          ) : null}

          <JornadasDoMes
            presenca={dados.presenca}
            editor={editor}
            membroId={membroSelecionado}
            onCorrigido={() => {
              setAviso({ tipo: 'ok', texto: 'Correção registrada.' });
              recarregar();
            }}
            onUnauthorized={sair}
          />

          <BancoHoras banco={dados.banco} />

          <Espelhos
            fechamentos={dados.fechamentos}
            podeAceitar={(f) => f.vigente && !f.assinado_em && f.membro_id === user?.id}
            editor={editor}
            membroId={membroSelecionado}
            competenciaPadrao={mesAnterior(hoje)}
            onFeito={(texto) => {
              setAviso({ tipo: 'ok', texto });
              recarregar();
            }}
            onErro={(e) => (e instanceof ApiError && e.status === 401 ? sair() : setAviso({ tipo: 'erro', texto: mensagem(e) }))}
          />
        </>
      )}
    </AppShell>
  );
}

function BaterPonto({
  jornadas,
  hoje,
  onFeito,
  onErro,
}: {
  jornadas: Jornada[];
  hoje: string;
  onFeito: (texto: string) => void;
  onErro: (e: unknown) => void;
}) {
  const aberta = jornadas.filter((j) => j.aberta).sort((a, b) => b.entrada_em.localeCompare(a.entrada_em))[0] ?? null;
  const fechadaHoje = jornadas.find((j) => !j.aberta && j.data_trabalho === hoje) ?? null;
  // Jornada estourada de dia anterior não impede a entrada de hoje (021c, item 1).
  const estouradaAntiga = aberta?.estourada === true && aberta.data_trabalho < hoje;
  const atual = estouradaAntiga ? null : aberta;
  const acao = proximaAcao(atual);
  const bloqueada = atual?.estourada === true || (acao === 'entrada' && fechadaHoje !== null);
  const [confirmando, setConfirmando] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const exibida = atual ?? fechadaHoje;

  const confirmar = async () => {
    setEnviando(true);
    try {
      await marcar(acao, acao === 'entrada' ? null : (atual?.versao ?? null));
      setConfirmando(false);
      onFeito(`${ACAO_LABEL[acao]} registrada.`);
    } catch (e) {
      setConfirmando(false);
      onErro(e);
    } finally {
      setEnviando(false);
    }
  };

  return (
    <section className="surface-card" aria-labelledby="ponto-hoje">
      <h2 className="surface-card-title" id="ponto-hoje">
        Hoje, {dataBR(hoje)}
      </h2>
      {estouradaAntiga || atual?.estourada ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>
            Jornada de {dataBR(aberta?.data_trabalho)} aberta há mais de 16 h: fechamento pendente. Peça a correção ao
            editor de metas e ponto.
          </span>
        </div>
      ) : null}
      <div className="detail-grid">
        {(
          [
            ['Entrada', exibida?.entrada_em],
            ['Saída para almoço', exibida?.almoco_saida_em],
            ['Volta do almoço', exibida?.almoco_volta_em],
            ['Saída', exibida?.saida_em],
          ] as const
        ).map(([rotulo, valor]) => (
          <div className="detail-meta-item" key={rotulo}>
            <span className="detail-meta-label">{rotulo}</span>
            <span className="tabular">{hora(valor)}</span>
          </div>
        ))}
        <div className="detail-meta-item">
          <span className="detail-meta-label">Jornada</span>
          <span className="tabular">{exibida?.segundos != null ? duracao(exibida.segundos) : exibida ? 'em andamento' : '—'}</span>
        </div>
      </div>
      {fechadaHoje && !atual ? (
        <p className="surface-card-desc">Jornada de hoje encerrada.</p>
      ) : (
        <button
          type="button"
          className="btn btn-primary"
          disabled={bloqueada || enviando}
          onClick={() => setConfirmando(true)}
        >
          Bater {ACAO_LABEL[acao].toLowerCase()}
        </button>
      )}
      <ModalDialog
        open={confirmando}
        title={`Confirmar ${ACAO_LABEL[acao].toLowerCase()}`}
        description="O horário registrado é o do servidor, no fuso de Brasília."
        onClose={() => setConfirmando(false)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setConfirmando(false)}>
              Cancelar
            </button>
            <button type="button" className="btn btn-primary" disabled={enviando} onClick={() => void confirmar()}>
              {enviando ? 'Registrando…' : 'Confirmar'}
            </button>
          </>
        }
      >
        <p>Registrar {ACAO_LABEL[acao].toLowerCase()} agora?</p>
      </ModalDialog>
    </section>
  );
}

const ORIGEM_LABEL: Record<string, string> = {
  batida: 'Batida',
  manual: 'Carga administrativa',
  correcao: 'Corrigida',
  legado_migrado: 'Legado',
};

function JornadasDoMes({
  presenca,
  editor,
  membroId,
  onCorrigido,
  onUnauthorized,
}: {
  presenca: Presenca;
  editor: boolean;
  membroId: string | null;
  onCorrigido: () => void;
  onUnauthorized: () => void;
}) {
  const [corrigindo, setCorrigindo] = useState<Jornada | 'nova' | null>(null);
  const linhas = [
    ...presenca.jornadas.map((j) => ({ data: j.data_trabalho, jornada: j, ref: null })),
    ...presenca.referencias.map((r) => ({ data: r.data, jornada: null, ref: r })),
  ].sort((a, b) => b.data.localeCompare(a.data));

  return (
    <section className="surface-card" aria-labelledby="ponto-jornadas">
      <div className="page-header">
        <h2 className="surface-card-title" id="ponto-jornadas">
          Jornadas do mês
        </h2>
        {editor && membroId ? (
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setCorrigindo('nova')}>
            Lançar dia
          </button>
        ) : null}
      </div>
      {presenca.pendentes > 0 ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{presenca.pendentes} jornada(s) com fechamento pendente por estouro (&gt; 16 h).</span>
        </div>
      ) : null}
      {linhas.length === 0 ? (
        <p className="surface-card-desc">Nenhuma jornada no período.</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Data</th>
                <th scope="col">Entrada</th>
                <th scope="col">Almoço</th>
                <th scope="col">Volta</th>
                <th scope="col">Saída</th>
                <th scope="col">Trabalhado</th>
                <th scope="col">Origem</th>
                {editor ? <th scope="col"><span className="sr-only">Ações</span></th> : null}
              </tr>
            </thead>
            <tbody>
              {linhas.map(({ data, jornada, ref }) =>
                jornada ? (
                  <tr key={jornada.id}>
                    <td className="tabular">{dataBR(data)}</td>
                    <td className="tabular">{hora(jornada.entrada_em)}</td>
                    <td className="tabular">{hora(jornada.almoco_saida_em)}</td>
                    <td className="tabular">{hora(jornada.almoco_volta_em)}</td>
                    <td className="tabular">{hora(jornada.saida_em)}</td>
                    <td className="tabular">
                      {jornada.estourada ? 'pendente (> 16 h)' : jornada.aberta ? 'aberta' : duracao(jornada.segundos)}
                    </td>
                    <td title={jornada.justificativa ?? undefined}>{ORIGEM_LABEL[jornada.origem] ?? jornada.origem}</td>
                    {editor ? (
                      <td>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCorrigindo(jornada)}>
                          Corrigir
                        </button>
                      </td>
                    ) : null}
                  </tr>
                ) : ref ? (
                  <tr key={`ref-${data}`}>
                    <td className="tabular">{dataBR(data)}</td>
                    <td className="tabular">{ref.entrada}</td>
                    <td className="tabular">{ref.almoco_saida ?? '—'}</td>
                    <td className="tabular">{ref.almoco_volta ?? '—'}</td>
                    <td className="tabular">{ref.saida}</td>
                    <td>—</td>
                    <td>Referência (fora do saldo)</td>
                    {editor ? <td /> : null}
                  </tr>
                ) : null,
              )}
            </tbody>
          </table>
        </div>
      )}
      {corrigindo && membroId ? (
        <CorrecaoDialog
          jornada={corrigindo === 'nova' ? null : corrigindo}
          membroId={membroId}
          onClose={() => setCorrigindo(null)}
          onSalvo={() => {
            setCorrigindo(null);
            onCorrigido();
          }}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
    </section>
  );
}

function CorrecaoDialog({
  jornada,
  membroId,
  onClose,
  onSalvo,
  onUnauthorized,
}: {
  jornada: Jornada | null;
  membroId: string;
  onClose: () => void;
  onSalvo: () => void;
  onUnauthorized: () => void;
}) {
  const formId = useId();
  const [campos, setCampos] = useState({
    entrada_em: isoParaLocal(jornada?.entrada_em),
    almoco_saida_em: isoParaLocal(jornada?.almoco_saida_em),
    almoco_volta_em: isoParaLocal(jornada?.almoco_volta_em),
    saida_em: isoParaLocal(jornada?.saida_em),
    justificativa: '',
  });
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    setErro(null);
    if (!campos.entrada_em || !campos.saida_em) return setErro('Informe entrada e saída.');
    if (Boolean(campos.almoco_saida_em) !== Boolean(campos.almoco_volta_em))
      return setErro('Informe saída e volta do almoço juntas.');
    const justificativa = campos.justificativa.trim();
    if (justificativa.length < 1 || justificativa.length > 500) return setErro('Justificativa de 1 a 500 caracteres.');
    setEnviando(true);
    try {
      await corrigir({
        membro_id: membroId,
        jornada_id: jornada?.id ?? null,
        versao_esperada: jornada?.versao ?? null,
        entrada_em: localParaIso(campos.entrada_em),
        almoco_saida_em: campos.almoco_saida_em ? localParaIso(campos.almoco_saida_em) : null,
        almoco_volta_em: campos.almoco_volta_em ? localParaIso(campos.almoco_volta_em) : null,
        saida_em: localParaIso(campos.saida_em),
        justificativa,
      });
      onSalvo();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return onUnauthorized();
      setErro(mensagem(err));
    } finally {
      setEnviando(false);
    }
  };

  const campo = (chave: 'entrada_em' | 'almoco_saida_em' | 'almoco_volta_em' | 'saida_em', rotulo: string) => (
    <label className="field">
      <span className="field-label">{rotulo}</span>
      <input
        className="input"
        type="datetime-local"
        value={campos[chave]}
        onChange={(e) => setCampos((c) => ({ ...c, [chave]: e.target.value }))}
      />
    </label>
  );

  return (
    <ModalDialog
      open
      title={jornada ? `Corrigir jornada de ${dataBR(jornada.data_trabalho)}` : 'Lançar dia manual'}
      description="Só o editor de metas e ponto corrige. A justificativa fica no histórico e no espelho."
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancelar
          </button>
          <button type="submit" form={formId} className="btn btn-primary" disabled={enviando}>
            {enviando ? 'Salvando…' : 'Salvar'}
          </button>
        </>
      }
    >
      <form id={formId} className="form-stack" onSubmit={(e) => void enviar(e)} noValidate>
        {campo('entrada_em', 'Entrada')}
        {campo('almoco_saida_em', 'Saída para almoço (opcional)')}
        {campo('almoco_volta_em', 'Volta do almoço (opcional)')}
        {campo('saida_em', 'Saída (pode ser no dia seguinte)')}
        <label className="field">
          <span className="field-label">Justificativa</span>
          <textarea
            className="textarea"
            maxLength={500}
            value={campos.justificativa}
            onChange={(e) => setCampos((c) => ({ ...c, justificativa: e.target.value }))}
          />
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

function BancoHoras({ banco }: { banco: Banco }) {
  return (
    <section className="surface-card" aria-labelledby="ponto-banco">
      <h2 className="surface-card-title" id="ponto-banco">
        Banco de horas
      </h2>
      <p className="surface-card-desc">
        Saldo atual: <strong className="tabular">{duracao(banco.saldo_atual, true)}</strong>
      </p>
      {banco.semanas.length === 0 ? (
        <p className="surface-card-desc">Nenhuma semana no período.</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Semana</th>
                <th scope="col">Trabalhado</th>
                <th scope="col">Esperado</th>
                <th scope="col">Saldo da semana</th>
                <th scope="col">Saldo acumulado</th>
              </tr>
            </thead>
            <tbody>
              {banco.semanas.map((s) => (
                <tr key={s.semana}>
                  <td className="tabular">
                    {dataBR(s.semana)} a {dataBR(s.fim)}
                  </td>
                  <td className="tabular">{duracao(s.trabalhado)}</td>
                  <td className="tabular">{duracao(s.esperado)}</td>
                  <td className="tabular">{duracao(s.delta, true)}</td>
                  <td className="tabular">{duracao(s.saldo_final, true)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Espelhos({
  fechamentos,
  podeAceitar,
  editor,
  membroId,
  competenciaPadrao,
  onFeito,
  onErro,
}: {
  fechamentos: Fechamento[];
  podeAceitar: (f: Fechamento) => boolean;
  editor: boolean;
  membroId: string | null;
  competenciaPadrao: string;
  onFeito: (texto: string) => void;
  onErro: (e: unknown) => void;
}) {
  const [competencia, setCompetencia] = useState(competenciaPadrao);
  const [ocupado, setOcupado] = useState(false);

  const executar = async (acao: () => Promise<unknown>, texto: string) => {
    setOcupado(true);
    try {
      await acao();
      onFeito(texto);
    } catch (e) {
      onErro(e);
    } finally {
      setOcupado(false);
    }
  };

  const [ano, mes] = competencia.split('-').map(Number) as [number, number];

  return (
    <section className="surface-card" aria-labelledby="ponto-espelho">
      <h2 className="surface-card-title" id="ponto-espelho">
        Espelho mensal
      </h2>
      <div className="cad-filtro" style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <label className="field">
          <span className="field-label">Competência</span>
          <input
            className="input"
            type="month"
            value={competencia}
            onChange={(e) => setCompetencia(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={ocupado || !ano || !mes}
          onClick={() => void executar(() => baixarExportacao(ano, mes, membroId), 'Exportação gerada.')}
        >
          Exportar XLSX
        </button>
        {editor && membroId ? (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={ocupado || !competencia}
            onClick={() => void executar(() => enviarFechamento(membroId, competencia), 'Espelho enviado para aceite.')}
          >
            Enviar espelho
          </button>
        ) : null}
      </div>
      {fechamentos.length === 0 ? (
        <p className="surface-card-desc">Nenhum espelho emitido.</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Competência</th>
                <th scope="col">Revisão</th>
                <th scope="col">Trabalhado</th>
                <th scope="col">Saldo das semanas</th>
                <th scope="col">Situação</th>
                <th scope="col">
                  <span className="sr-only">Ações</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {fechamentos.map((f) => (
                <tr key={f.id}>
                  <td className="tabular">{f.competencia.slice(0, 7)}</td>
                  <td className="tabular">{f.revisao}</td>
                  <td className="tabular">{duracao(f.segundos_trabalhados)}</td>
                  <td className="tabular">{duracao(f.saldo_semanal_segundos, true)}</td>
                  <td>
                    {f.assinado_em
                      ? `Aceito em ${dataBR(f.assinado_em)}`
                      : !f.vigente
                        ? f.reaberto_em
                          ? 'Reaberto para nova revisão'
                          : 'Substituído'
                        : 'Aguardando aceite'}
                  </td>
                  <td>
                    {podeAceitar(f) ? (
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={ocupado}
                        onClick={() => void executar(() => aceitarFechamento(f.id), 'Espelho aceito.')}
                      >
                        Aceitar
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
