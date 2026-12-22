import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconClock, IconDownload, IconPlus, IconShield } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { mesBR, useAcessoMetas } from '../metas/api';
import { Carregando, EstadoVazio } from '../metas/ui';
import {
  ACAO_LABEL,
  aceitarFechamento,
  baixarExportacao,
  corrigir,
  dataBR,
  decidirDia,
  duracao,
  enviarFechamento,
  hojeSP,
  hora,
  isoParaLocal,
  lerBanco,
  lerPresenca,
  listarFechamentos,
  listarJornadasLongas,
  listarParticipantes,
  localParaIso,
  marcar,
  proximaAcao,
  type Banco,
  type DecisaoDia,
  type DiaSemBatida,
  type Fechamento,
  type Jornada,
  type JornadaLonga,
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
  const [longas, setLongas] = useState<JornadaLonga[]>([]);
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

  useEffect(() => {
    if (!editor) return;
    const c = new AbortController();
    listarJornadasLongas(c.signal).then(setLongas).catch(tratarErro);
    return () => c.abort();
  }, [editor, reload, tratarErro]);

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
                  {p.a_justificar > 0 ? ` · ${p.a_justificar} a justificar` : ''}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </div>

      {aviso ? (
        <div
          className={aviso.tipo === 'ok' ? 'alert alert-success' : 'alert alert-error'}
          role="alert"
          style={{ marginBottom: 16 }}
        >
          {aviso.tipo === 'erro' ? IconAlert : null}
          <span>{aviso.texto}</span>
        </div>
      ) : null}

      {editor && longas.length > 0 ? <AvisoJornadasLongas longas={longas} /> : null}

      {estado === 'sem-acesso' ? (
        <EstadoVazio
          icone={IconShield}
          titulo="Sem acesso ao ponto"
          desc="Você não participa do controle de ponto. Fale com o editor de metas e ponto."
        />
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
        <Carregando rotulo="Carregando ponto…" alturas={[170, 300, 200]} />
      ) : (
        <div className="mp-stack">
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

          <DiasSemBatida
            banco={dados.banco}
            editor={editor}
            membroId={membroSelecionado}
            onDecidido={() => {
              setAviso({ tipo: 'ok', texto: 'Decisão registrada.' });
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
        </div>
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
    <section className="surface-card mp-card" aria-labelledby="ponto-hoje">
      <div className="mp-card-head">
        <h2 className="mp-card-title" id="ponto-hoje">
          Hoje, {dataBR(hoje)}
        </h2>
        {exibida ? (
          <span className={atual ? 'badge badge-success' : 'badge badge-neutral'}>
            <span className="badge-dot" aria-hidden="true" />
            {atual ? 'Jornada em andamento' : 'Jornada encerrada'}
          </span>
        ) : null}
        <div className="mp-card-head-fim">
          {fechadaHoje && !atual ? (
            <p className="surface-card-desc">Jornada de hoje encerrada.</p>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              disabled={bloqueada || enviando}
              onClick={() => setConfirmando(true)}
            >
              {IconClock}
              Bater {ACAO_LABEL[acao].toLowerCase()}
            </button>
          )}
        </div>
      </div>
      {estouradaAntiga || atual?.estourada ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>
            Jornada de {dataBR(aberta?.data_trabalho)} aberta há mais de 16 h: fechamento pendente. Peça a correção ao
            editor de metas e ponto.
          </span>
        </div>
      ) : null}
      <ol className="mp-batidas">
        {(
          [
            ['Entrada', exibida?.entrada_em],
            ['Saída para almoço', exibida?.almoco_saida_em],
            ['Volta do almoço', exibida?.almoco_volta_em],
            ['Saída', exibida?.saida_em],
          ] as const
        ).map(([rotulo, valor]) => (
          <li className={valor ? 'mp-batida feita' : 'mp-batida'} key={rotulo}>
            <span className="mp-batida-rotulo">{rotulo}</span>
            <span className="mp-batida-valor">{hora(valor)}</span>
          </li>
        ))}
        <li className="mp-batida">
          <span className="mp-batida-rotulo">Jornada</span>
          <span className="mp-batida-valor">
            {exibida?.segundos != null ? duracao(exibida.segundos) : exibida ? 'em andamento' : '—'}
          </span>
        </li>
      </ol>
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

const ORIGEM_BADGE: Record<string, string> = {
  batida: 'badge-neutral',
  correcao: 'badge-warn',
};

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
    <section className="surface-card mp-card" aria-labelledby="ponto-jornadas">
      <div className="mp-card-head">
        <h2 className="mp-card-title" id="ponto-jornadas">
          Jornadas do mês
        </h2>
        {editor && membroId ? (
          <div className="mp-card-head-fim">
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setCorrigindo('nova')}>
              {IconPlus}
              Lançar dia
            </button>
          </div>
        ) : null}
      </div>
      {presenca.pendentes > 0 ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{presenca.pendentes} jornada(s) com fechamento pendente por estouro (&gt; 16 h).</span>
        </div>
      ) : null}
      {linhas.length === 0 ? (
        <p className="mp-vazio">Nenhuma jornada no período.</p>
      ) : (
        <div className="table-scroll mp-tabela">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Data</th>
                <th scope="col">Entrada</th>
                <th scope="col">Almoço</th>
                <th scope="col">Volta</th>
                <th scope="col">Saída</th>
                <th scope="col" className="num-col">Trabalhado</th>
                <th scope="col">Origem</th>
                {editor ? (
                  <th scope="col" className="mp-acoes col-acoes">
                    <span className="sr-only">Ações</span>
                  </th>
                ) : null}
              </tr>
            </thead>
            <tbody>
              {linhas.map(({ data, jornada, ref }) =>
                jornada ? (
                  <tr key={jornada.id}>
                    <td className="tabular mp-nome">{dataBR(data)}</td>
                    <td className="tabular">{hora(jornada.entrada_em)}</td>
                    <td className="tabular">{hora(jornada.almoco_saida_em)}</td>
                    <td className="tabular">{hora(jornada.almoco_volta_em)}</td>
                    <td className="tabular">{hora(jornada.saida_em)}</td>
                    <td className="num-col">
                      {jornada.estourada ? (
                        <span className="badge badge-error">pendente (&gt; 16 h)</span>
                      ) : jornada.aberta ? (
                        <span className="badge badge-success">aberta</span>
                      ) : (
                        duracao(jornada.segundos)
                      )}
                    </td>
                    <td title={jornada.justificativa ?? undefined}>
                      <span className={`badge ${ORIGEM_BADGE[jornada.origem] ?? 'badge-neutral'}`}>
                        {ORIGEM_LABEL[jornada.origem] ?? jornada.origem}
                      </span>
                    </td>
                    {editor ? (
                      <td className="mp-acoes col-acoes">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCorrigindo(jornada)}>
                          Corrigir
                        </button>
                      </td>
                    ) : null}
                  </tr>
                ) : ref ? (
                  <tr key={`ref-${data}`}>
                    <td className="tabular mp-nome">{dataBR(data)}</td>
                    <td className="tabular">{ref.entrada}</td>
                    <td className="tabular">{ref.almoco_saida ?? '—'}</td>
                    <td className="tabular">{ref.almoco_volta ?? '—'}</td>
                    <td className="tabular">{ref.saida}</td>
                    <td className="num-col">—</td>
                    <td>
                      <span className="badge">Referência (fora do saldo)</span>
                    </td>
                    {editor ? <td className="mp-acoes col-acoes" /> : null}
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

/** Só lista: o horário gravado muda apenas por correção do editor. */
function AvisoJornadasLongas({ longas }: { longas: JornadaLonga[] }) {
  return (
    <div className="alert alert-warn" role="status" style={{ marginBottom: 16 }}>
      {IconAlert}
      <div>
        <strong>{longas.length} jornada(s) fechada(s) com mais de 16 h. Confira os horários:</strong>
        <ul>
          {longas.map((j) => (
            <li key={j.id}>
              {j.nome}, {dataBR(j.data_trabalho)}: {hora(j.entrada_em)} a {hora(j.saida_em)} (
              {duracao((Date.parse(j.saida_em) - Date.parse(j.entrada_em)) / 1000)})
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

const DECISAO_LABEL = { abonado: 'Abonado', falta: 'Falta' } as const;

function DiasSemBatida({
  banco,
  editor,
  membroId,
  onDecidido,
  onUnauthorized,
}: {
  banco: Banco;
  editor: boolean;
  membroId: string | null;
  onDecidido: () => void;
  onUnauthorized: () => void;
}) {
  const [decidindo, setDecidindo] = useState<DiaSemBatida | null>(null);
  if (banco.sem_batida.length === 0) return null;
  const dias = [...banco.sem_batida].sort(
    (a, b) => Number(a.decisao !== null) - Number(b.decisao !== null) || b.data.localeCompare(a.data),
  );
  return (
    <section className="surface-card mp-card" aria-labelledby="ponto-sem-batida">
      <div className="mp-card-head">
        <div>
          <h2 className="mp-card-title" id="ponto-sem-batida">
            Dias sem batida
          </h2>
          <p className="surface-card-desc">
            Dia a justificar fica fora do saldo até o editor decidir. Abonado não desconta; falta desconta 8h24.
          </p>
        </div>
        <span className={`mp-card-head-fim badge ${banco.a_justificar > 0 ? 'badge-warn' : 'badge-neutral'}`}>
          {banco.a_justificar} a justificar
        </span>
      </div>
      <div className="table-scroll mp-tabela">
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">Data</th>
              <th scope="col">Situação</th>
              <th scope="col">Motivo</th>
              {editor ? (
                <th scope="col" className="mp-acoes col-acoes">
                  <span className="sr-only">Ações</span>
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {dias.map((d) => (
              <tr key={d.data}>
                <td className="tabular mp-nome">{dataBR(d.data)}</td>
                <td>
                  <span className={`badge ${d.decisao === null ? 'badge-warn' : 'badge-neutral'}`}>
                    {d.decisao === null ? 'A justificar' : DECISAO_LABEL[d.decisao]}
                  </span>
                </td>
                <td>{d.motivo ?? '—'}</td>
                {editor ? (
                  <td className="mp-acoes col-acoes">
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      aria-label={`${d.decisao === null ? 'Decidir' : 'Mudar decisão de'} ${dataBR(d.data)}`}
                      onClick={() => setDecidindo(d)}
                    >
                      {d.decisao === null ? 'Decidir' : 'Mudar'}
                    </button>
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {decidindo && membroId ? (
        <DecisaoDiaDialog
          dia={decidindo}
          membroId={membroId}
          onClose={() => setDecidindo(null)}
          onSalvo={() => {
            setDecidindo(null);
            onDecidido();
          }}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
    </section>
  );
}

function DecisaoDiaDialog({
  dia,
  membroId,
  onClose,
  onSalvo,
  onUnauthorized,
}: {
  dia: DiaSemBatida;
  membroId: string;
  onClose: () => void;
  onSalvo: () => void;
  onUnauthorized: () => void;
}) {
  const formId = useId();
  const [decisao, setDecisao] = useState<DecisaoDia['decisao']>(dia.decisao ?? 'abonado');
  const [motivo, setMotivo] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    if (!motivo.trim()) return setErro('Informe o motivo.');
    setErro(null);
    setEnviando(true);
    try {
      await decidirDia({ membro_id: membroId, data: dia.data, decisao, motivo: motivo.trim() });
      onSalvo();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return onUnauthorized();
      setErro(mensagem(err));
    } finally {
      setEnviando(false);
    }
  };

  return (
    <ModalDialog
      open
      title={`Dia sem batida: ${dataBR(dia.data)}`}
      description="Se a pessoa trabalhou, feche e use Lançar dia. A decisão fica registrada com autor e motivo."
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
        <label className="field">
          <span className="field-label">Decisão</span>
          <select
            className="select"
            value={decisao}
            onChange={(e) => setDecisao(e.target.value as DecisaoDia['decisao'])}
          >
            <option value="abonado">Abonar (não desconta)</option>
            <option value="falta">Falta (desconta 8h24)</option>
          </select>
        </label>
        <label className="field">
          <span className="field-label">Motivo</span>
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

const sinal = (segundos: number) => (segundos < 0 ? 'mp-neg' : segundos > 0 ? 'mp-pos' : undefined);

function BancoHoras({ banco }: { banco: Banco }) {
  return (
    <section className="surface-card mp-card" aria-labelledby="ponto-banco">
      <div className="mp-card-head">
        <div>
          <h2 className="mp-card-title" id="ponto-banco">
            Banco de horas
          </h2>
          <p className="surface-card-desc">
            Meta semanal de 42 h; o saldo acumula semana a semana. Feriado nacional e dia a justificar não geram hora
            devida.
          </p>
        </div>
        <p className="mp-card-head-fim mp-saldo" style={{ margin: '0 0 0 auto' }}>
          <span>Saldo atual:</span>
          <strong className={sinal(banco.saldo_atual)}>{duracao(banco.saldo_atual, true)}</strong>
        </p>
      </div>
      {banco.semanas.length === 0 ? (
        <p className="mp-vazio">Nenhuma semana no período.</p>
      ) : (
        <div className="table-scroll mp-tabela">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Semana</th>
                <th scope="col" className="num-col">Trabalhado</th>
                <th scope="col" className="num-col">Esperado</th>
                <th scope="col" className="num-col">Saldo da semana</th>
                <th scope="col" className="num-col">Saldo acumulado</th>
              </tr>
            </thead>
            <tbody>
              {banco.semanas.map((s) => (
                <tr key={s.semana}>
                  <td className="tabular mp-nome">
                    {dataBR(s.semana)} a {dataBR(s.fim)}
                  </td>
                  <td className="num-col">{duracao(s.trabalhado)}</td>
                  <td className="num-col">{duracao(s.esperado)}</td>
                  <td className="num-col">
                    <span className={sinal(s.delta)}>{duracao(s.delta, true)}</span>
                  </td>
                  <td className="num-col">
                    <span className={sinal(s.saldo_final)}>{duracao(s.saldo_final, true)}</span>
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
    <section className="surface-card mp-card" aria-labelledby="ponto-espelho">
      <div>
        <h2 className="mp-card-title" id="ponto-espelho">
          Espelho mensal
        </h2>
        <p className="surface-card-desc">Fechamento do mês para aceite do participante e exportação em planilha.</p>
      </div>
      <div className="mp-painel" style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'flex-end' }}>
        <label className="field" style={{ minWidth: 180 }}>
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
          {IconDownload}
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
        <p className="mp-vazio">Nenhum espelho emitido.</p>
      ) : (
        <div className="table-scroll mp-tabela">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Competência</th>
                <th scope="col" className="num-col">Revisão</th>
                <th scope="col" className="num-col">Trabalhado</th>
                <th scope="col" className="num-col">Saldo das semanas</th>
                <th scope="col">Situação</th>
                <th scope="col" className="mp-acoes col-acoes">
                  <span className="sr-only">Ações</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {fechamentos.map((f) => (
                <tr key={f.id}>
                  <td className="tabular mp-nome">{mesBR(f.competencia)}</td>
                  <td className="num-col">{f.revisao}</td>
                  <td className="num-col">{duracao(f.segundos_trabalhados)}</td>
                  <td className="num-col">
                    <span className={sinal(f.saldo_semanal_segundos)}>{duracao(f.saldo_semanal_segundos, true)}</span>
                  </td>
                  <td>
                    <span
                      className={`badge ${f.assinado_em ? 'badge-success' : f.vigente ? 'badge-warn' : 'badge-neutral'}`}
                    >
                      {f.assinado_em
                        ? `Aceito em ${dataBR(f.assinado_em)}`
                        : !f.vigente
                          ? f.reaberto_em
                            ? 'Reaberto para nova revisão'
                            : 'Substituído'
                          : 'Aguardando aceite'}
                    </span>
                  </td>
                  <td className="mp-acoes col-acoes">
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
