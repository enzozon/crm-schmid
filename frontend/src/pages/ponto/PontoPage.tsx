import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { MotionConfig } from 'motion/react';
import { ApiError } from '../../api/client';
import { getIniciais } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { Decisoes, type ItemDecisao } from '../../components/comum/Decisoes';
import { Numero } from '../../components/comum/Numero';
import { Sanfona, type ItemSanfona } from '../../components/comum/Sanfona';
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
  type Acao,
  type Banco,
  type DecisaoDia,
  type DiaSemBatida,
  type Fechamento,
  type Jornada,
  type JornadaLonga,
  type Participante,
  type Presenca,
} from './api';
import './ponto.css';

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

/** Data de São Paulo de um instante ISO (à noite, a data em UTC já é a do dia seguinte). */
const diaSP = (iso: string) => dataBR(hojeSP(new Date(iso)));

const sinalClasse = (segundos: number) => (segundos < 0 ? 'ponto-neg' : segundos > 0 ? 'ponto-pos' : undefined);
const sinalSaldo = (segundos: number) => (segundos < 0 ? 'neg' : segundos > 0 ? 'pos' : '');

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
  const [corrigindo, setCorrigindo] = useState<Jornada | 'nova' | null>(null);
  const [decidindoDia, setDecidindoDia] = useState<DiaSemBatida | null>(null);
  const [aceitandoEspelho, setAceitandoEspelho] = useState<Fechamento | null>(null);
  const [erroAceite, setErroAceite] = useState<string | null>(null);
  const [ocupadoEspelho, setOcupadoEspelho] = useState(false);
  const [sanfonaAberta, setSanfonaAberta] = useState<string | null>(null);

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
  }, [reload, tratarErro]);

  const souParticipante = participantes?.some((p) => p.membro_id === user?.id) ?? false;
  // Editor que não participa do ponto começa no primeiro participante da lista.
  const membroSelecionado = membro ?? (souParticipante ? (user?.id ?? null) : (participantes?.[0]?.membro_id ?? null));
  const alvo = membroSelecionado && membroSelecionado !== user?.id ? membroSelecionado : null;
  const proprio = alvo === null;
  const participanteAtual = participantes?.find((p) => p.membro_id === membroSelecionado) ?? null;

  const temParticipantes = (participantes?.length ?? 0) > 0;

  useEffect(() => {
    if (!temParticipantes) return;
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
  }, [temParticipantes, alvo, hoje, reload, tratarErro]);

  useEffect(() => {
    if (!editor) return;
    const c = new AbortController();
    listarJornadasLongas(c.signal).then(setLongas).catch(tratarErro);
    return () => c.abort();
  }, [editor, reload, tratarErro]);

  const recarregar = () => setReload((k) => k + 1);

  const trocarParticipante = (id: string) => {
    // Mesma pessoa não refaz a leitura: 'carregando' ficaria para sempre.
    if (id === membroSelecionado) return;
    setMembro(id);
    setEstado('carregando');
    setAviso(null);
    setCorrigindo(null);
    setDecidindoDia(null);
    setAceitandoEspelho(null);
    setErroAceite(null);
  };

  const confirmarAceiteEspelho = async () => {
    if (!aceitandoEspelho) return;
    setOcupadoEspelho(true);
    setErroAceite(null);
    try {
      await aceitarFechamento(aceitandoEspelho.id);
      setAceitandoEspelho(null);
      setAviso({ tipo: 'ok', texto: 'Espelho aceito.' });
      recarregar();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setAceitandoEspelho(null);
        sair();
      } else {
        setErroAceite(mensagem(e));
      }
    } finally {
      setOcupadoEspelho(false);
    }
  };

  const executarEspelho = async (acao: () => Promise<unknown>, texto: string) => {
    setOcupadoEspelho(true);
    try {
      await acao();
      setAviso({ tipo: 'ok', texto });
      recarregar();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) sair();
      else setAviso({ tipo: 'erro', texto: mensagem(e) });
    } finally {
      setOcupadoEspelho(false);
    }
  };

  const podeAceitar = (f: Fechamento) => f.vigente && !f.assinado_em && f.membro_id === user?.id;

  const itensDecisao: ItemDecisao[] = [];
  if (dados) {
    // 1. Jornadas abertas acima de 16 h: o editor fecha; o titular acompanha.
    const estouradas = dados.presenca.jornadas.filter((item) => item.estourada);
    for (const j of estouradas) {
      itensDecisao.push(
        editor
          ? {
              id: `estourada-${j.id}`,
              titulo: `Jornada de ${dataBR(j.data_trabalho)} aberta há mais de 16 h`,
              texto: `Entrada às ${hora(j.entrada_em)}. Informe o horário de saída para encerrar o dia.`,
              acoes: (
                <button type="button" className="btn btn-primary" onClick={() => setCorrigindo(j)}>
                  Fechar jornada
                </button>
              ),
            }
          : {
              id: `estourada-${j.id}`,
              titulo: `Jornada de ${dataBR(j.data_trabalho)} sem saída`,
              texto: `Entrada às ${hora(j.entrada_em)}. O editor de metas e ponto precisa informar a saída.`,
              acoes: <span className="badge badge-warn">Aguardando editor</span>,
            },
      );
    }
    // A contagem da API cobre todo o histórico; a lista, só o período mostrado.
    const estouradasAntigas = Math.max(0, dados.presenca.pendentes - estouradas.length);
    if (estouradasAntigas > 0) {
      itensDecisao.push({
        id: 'estouradas-antigas',
        titulo: `${estouradasAntigas} ${estouradasAntigas === 1 ? 'jornada antiga' : 'jornadas antigas'} sem saída`,
        texto: `Começou antes de ${dataBR(inicioPeriodo(hoje))}, fora do período mostrado, e continua sem saída.`,
        acoes: <span className="badge badge-warn">{editor ? 'Fechamento pendente' : 'Aguardando editor'}</span>,
      });
    }

    // 2. Dias úteis sem batida aguardando decisão.
    const diasPendentes = [...dados.banco.sem_batida]
      .filter((d) => d.decisao === null)
      .sort((a, b) => b.data.localeCompare(a.data));
    if (editor && diasPendentes.length > 0) {
      const datas = diasPendentes.map((d) => dataBR(d.data)).join(', ');
      itensDecisao.push({
        id: 'sem-batida-editor',
        titulo:
          diasPendentes.length === 1
            ? `Dia sem batida em ${dataBR(diasPendentes[0]!.data)}`
            : `${diasPendentes.length} dias sem batida para decidir`,
        texto:
          diasPendentes.length === 1
            ? 'Fica fora do saldo até decidir. Abonar não desconta; falta desconta 8h24.'
            : `Datas: ${datas}. Ficam fora do saldo até decidir (abonar não desconta; falta desconta 8h24).`,
        acoes: (
          <>
            {diasPendentes.map((d) => (
              <button key={d.data} type="button" className="btn btn-primary" onClick={() => setDecidindoDia(d)}>
                Decidir {dataBR(d.data)}
              </button>
            ))}
          </>
        ),
      });
    } else if (!editor && dados.banco.a_justificar > 0) {
      const datas = diasPendentes.map((d) => dataBR(d.data)).join(', ');
      const datasTexto = datas ? ` (${datas})` : '';
      itensDecisao.push({
        id: 'sem-batida-titular',
        titulo: `${dados.banco.a_justificar} a justificar`,
        texto: `Dia(s) sem batida${datasTexto} ficam fora do saldo até decisão do editor de metas e ponto.`,
        acoes: <span className="badge badge-warn">Aguardando editor</span>,
      });
    }

    // 3. Espelho mensal aguardando aceite.
    for (const f of dados.fechamentos.filter((item) => item.vigente && !item.assinado_em)) {
      if (podeAceitar(f)) {
        itensDecisao.push({
          id: `espelho-${f.id}`,
          titulo: `Espelho de ${mesBR(f.competencia)} aguardando aceite`,
          texto: `Trabalhado: ${duracao(f.segundos_trabalhados)} · Saldo das semanas: ${duracao(f.saldo_semanal_segundos, true)}.`,
          acoes: (
            <button
              type="button"
              className="btn btn-primary"
              disabled={ocupadoEspelho}
              onClick={() => {
                setErroAceite(null);
                setAceitandoEspelho(f);
              }}
            >
              Aceitar
            </button>
          ),
        });
      } else if (editor) {
        itensDecisao.push({
          id: `espelho-pendente-${f.id}`,
          titulo: `Espelho de ${mesBR(f.competencia)} sem aceite`,
          texto: `Enviado em ${diaSP(f.solicitado_em)}. Aguardando aceite de ${participanteAtual?.nome ?? 'participante'}.`,
          acoes: (
            <a href="#ponto-espelho" className="btn btn-secondary">
              Ver espelhos
            </a>
          ),
        });
      }
    }

    // 4. Jornadas fechadas com mais de 16 h do participante escolhido (demais membros ficam no aviso da equipe).
    const longasPessoa = editor ? longas.filter((j) => j.membro_id === membroSelecionado) : [];
    if (longasPessoa.length > 0) {
      itensDecisao.push({
        id: 'jornadas-longas',
        titulo: `${longasPessoa.length} jornada(s) fechada(s) com mais de 16 h`,
        texto: longasPessoa
          .map(
            (j) =>
              `${dataBR(j.data_trabalho)}: ${hora(j.entrada_em)} a ${hora(j.saida_em)} (${duracao((Date.parse(j.saida_em) - Date.parse(j.entrada_em)) / 1000)})`,
          )
          .join(' · '),
        // A lista de jornadas só tem o período mostrado.
        acoes: longasPessoa.some((j) => j.data_trabalho >= inicioPeriodo(hoje)) ? (
          <a href="#ponto-jornadas" className="btn btn-secondary">
            Conferir nas jornadas
          </a>
        ) : null,
      });
    }
  }

  const longasEquipe = editor ? longas.filter((j) => j.membro_id !== membroSelecionado) : [];

  const diasDecididos = dados
    ? [...dados.banco.sem_batida]
        .filter((d) => d.decisao !== null)
        .sort((a, b) => b.data.localeCompare(a.data))
    : [];

  const sanfonaItens: ItemSanfona[] = [];
  if (diasDecididos.length > 0) {
    sanfonaItens.push({
      id: 'resolvidos',
      estado: dados?.banco.a_justificar === 0 ? 'ok' : 'espera',
      titulo: `${diasDecididos.length} ${diasDecididos.length === 1 ? 'dia sem batida resolvido' : 'dias sem batida resolvidos'}`,
      conteudo: (
        <ul className="ponto-resolvidos">
          {diasDecididos.map((d) => (
            <li key={d.data} className="ponto-resolvido">
              <div className="ponto-resolvido-info">
                <strong className="tabular">{dataBR(d.data)}</strong>
                <span className={`badge ${d.decisao === 'falta' ? 'badge-error' : 'badge-success'}`}>
                  {d.decisao === 'falta' ? 'Falta' : 'Abonado'}
                </span>
                <span>{d.motivo ?? '—'}</span>
              </div>
              {editor ? (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  aria-label={`Mudar decisão de ${dataBR(d.data)}`}
                  onClick={() => setDecidindoDia(d)}
                >
                  Mudar
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ),
    });
  }
  sanfonaItens.push({
    id: 'regras',
    estado: 'fora',
    titulo: 'Regras do banco de horas e espelho',
    conteudo: (
      <ul className="ponto-regras">
        <li>Meta semanal de 42 h (8h24 por dia útil). O saldo acumula semana a semana.</li>
        <li>Feriado nacional e dia a justificar não geram hora devida. Abonado não desconta; falta desconta 8h24.</li>
        <li>Jornada que passa de 16 h sem saída bloqueia nova batida do mesmo dia até correção do editor.</li>
        <li>O espelho mensal é fechado após o fim do mês e fica disponível para aceite do titular.</li>
      </ul>
    ),
  });

  const tituloDecisoes =
    itensDecisao.length === 0
      ? 'Tudo em dia'
      : itensDecisao.length === 1
        ? '1 ponto para resolver'
        : `${itensDecisao.length} pontos para resolver`;

  return (
    <AppShell sectionTitle="Ponto" wide>
      <MotionConfig reducedMotion="user">
        <div className="ponto-pagina">
          <div className="page-header">
            <div>
              <h1 className="page-title">Ponto</h1>
              <p className="page-desc">
                Batidas do dia, pendências para resolver, banco de horas e espelho mensal.
              </p>
            </div>
            {editor && participantes && participantes.length > 0 ? (
              <label className="field ponto-seletor">
                <span className="field-label">Participante</span>
                <select
                  className="select"
                  value={membroSelecionado ?? ''}
                  onChange={(e) => trocarParticipante(e.target.value)}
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

          {editor && longasEquipe.length > 0 ? (
            <AvisoJornadasLongas longas={longasEquipe} onSelecionar={trocarParticipante} />
          ) : null}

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
            <Carregando rotulo="Carregando ponto…" alturas={[210, 260, 200]} />
          ) : (
            <>
              <div className="ponto-topo">
                {proprio ? (
                  <BaterPonto
                    jornadas={dados.presenca.jornadas}
                    banco={dados.banco}
                    hoje={hoje}
                    onFeito={(texto) => {
                      setAviso({ tipo: 'ok', texto });
                      recarregar();
                    }}
                    onErro={(e) =>
                      e instanceof ApiError && e.status === 401
                        ? sair()
                        : setAviso({ tipo: 'erro', texto: mensagem(e) })
                    }
                  />
                ) : (
                  <ResumoParticipante
                    participante={participanteAtual}
                    participantes={participantes ?? []}
                    presenca={dados.presenca}
                    banco={dados.banco}
                    fechamentos={dados.fechamentos}
                    onSelecionar={trocarParticipante}
                  />
                )}

                <Decisoes
                  rotulo="O que pede ação"
                  titulo={tituloDecisoes}
                  vazio="Nenhuma jornada pendente, dia sem batida ou espelho aguardando ação."
                  itens={itensDecisao}
                />
              </div>

              <div className="ponto-secoes">
                <JornadasDoMes
                  presenca={dados.presenca}
                  editor={editor}
                  membroId={membroSelecionado}
                  onLancarDia={() => setCorrigindo('nova')}
                  onCorrigir={(j) => setCorrigindo(j)}
                />

                <BancoHoras banco={dados.banco} />

                <Espelhos
                  fechamentos={dados.fechamentos}
                  editor={editor}
                  membroId={membroSelecionado}
                  competenciaPadrao={mesAnterior(hoje)}
                  ocupado={ocupadoEspelho}
                  onExecutar={executarEspelho}
                />

                <Sanfona itens={sanfonaItens} aberto={sanfonaAberta} onAbrir={setSanfonaAberta} />
              </div>

              {corrigindo && membroSelecionado ? (
                <CorrecaoDialog
                  jornada={corrigindo === 'nova' ? null : corrigindo}
                  membroId={membroSelecionado}
                  onClose={() => setCorrigindo(null)}
                  onSalvo={() => {
                    setCorrigindo(null);
                    setAviso({ tipo: 'ok', texto: 'Correção registrada.' });
                    recarregar();
                  }}
                  onUnauthorized={sair}
                />
              ) : null}

              {decidindoDia && membroSelecionado ? (
                <DecisaoDiaDialog
                  dia={decidindoDia}
                  membroId={membroSelecionado}
                  onClose={() => setDecidindoDia(null)}
                  onSalvo={() => {
                    setDecidindoDia(null);
                    setAviso({ tipo: 'ok', texto: 'Decisão registrada.' });
                    recarregar();
                  }}
                  onUnauthorized={sair}
                />
              ) : null}

              {aceitandoEspelho ? (
                <AceiteEspelhoDialog
                  fechamento={aceitandoEspelho}
                  ocupado={ocupadoEspelho}
                  erro={erroAceite}
                  onClose={() => {
                    if (!ocupadoEspelho) {
                      setAceitandoEspelho(null);
                      setErroAceite(null);
                    }
                  }}
                  onConfirmar={() => void confirmarAceiteEspelho()}
                />
              ) : null}
            </>
          )}
        </div>
      </MotionConfig>
    </AppShell>
  );
}

function BaterPonto({
  jornadas,
  banco,
  hoje,
  onFeito,
  onErro,
}: {
  jornadas: Jornada[];
  banco: Banco;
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
  const ultimaSemana = banco.semanas.at(-1) ?? null;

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

  const etapas: readonly { chave: Acao; rotulo: string; valor: string | null | undefined }[] = [
    { chave: 'entrada', rotulo: 'Entrada', valor: exibida?.entrada_em },
    { chave: 'saida_almoco', rotulo: 'Almoço', valor: exibida?.almoco_saida_em },
    { chave: 'volta_almoco', rotulo: 'Volta', valor: exibida?.almoco_volta_em },
    { chave: 'saida', rotulo: 'Saída', valor: exibida?.saida_em },
  ];

  return (
    <section className="ponto-quadro" aria-labelledby="ponto-hoje">
      <div className="ponto-quadro-topo">
        <div className="ponto-quadro-titulo">
          <h2 id="ponto-hoje">Hoje, {dataBR(hoje)}</h2>
          {exibida ? (
            <span className={atual ? 'badge badge-success' : 'badge badge-neutral'}>
              <span className="badge-dot" aria-hidden="true" />
              {atual ? 'Jornada em andamento' : 'Jornada encerrada'}
            </span>
          ) : null}
        </div>
        {fechadaHoje && !atual ? (
          <p className="ponto-encerrada">Jornada de hoje encerrada.</p>
        ) : (
          <button
            type="button"
            className="btn btn-primary ponto-btn-bater"
            disabled={bloqueada || enviando}
            onClick={() => setConfirmando(true)}
          >
            {IconClock}
            Bater {ACAO_LABEL[acao].toLowerCase()}
          </button>
        )}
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

      <ol className="ponto-batidas">
        {etapas.map((etapa) => {
          const feita = Boolean(etapa.valor);
          const proxima = !bloqueada && !fechadaHoje && acao === etapa.chave;
          const classe = feita ? 'ponto-batida feita' : proxima ? 'ponto-batida proxima' : 'ponto-batida';
          return (
            <li className={classe} key={etapa.chave}>
              <span className="ponto-batida-rotulo">{etapa.rotulo}</span>
              <span className="ponto-batida-valor">{hora(etapa.valor)}</span>
              {proxima ? <span className="ponto-batida-sub">Próxima batida</span> : null}
            </li>
          );
        })}
        <li className="ponto-batida">
          <span className="ponto-batida-rotulo">Jornada</span>
          {exibida?.segundos != null ? (
            <span className="ponto-batida-valor">{duracao(exibida.segundos)}</span>
          ) : exibida ? (
            <span className="ponto-batida-status">Em andamento</span>
          ) : (
            <span className="ponto-batida-valor">—</span>
          )}
        </li>
      </ol>

      <div className="ponto-saldo-rodape">
        <div className="ponto-saldo-bloco">
          <span className="ponto-saldo-rotulo">Saldo atual:</span>
          <div className={`ponto-saldo-numero ${sinalSaldo(banco.saldo_atual)}`}>
            <Numero texto={duracao(banco.saldo_atual, true)} />
          </div>
        </div>
        <p className="ponto-saldo-contexto">
          {ultimaSemana
            ? `Semana atual (${dataBR(ultimaSemana.semana)}): ${duracao(ultimaSemana.delta, true)}`
            : 'Meta semanal de 42 h'}
        </p>
      </div>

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

function AvisoJornadasLongas({
  longas,
  onSelecionar,
}: {
  longas: JornadaLonga[];
  onSelecionar: (id: string) => void;
}) {
  const pessoas = Array.from(new Map(longas.map((j) => [j.membro_id, j.nome])).entries());

  return (
    <div className="alert alert-warn ponto-aviso-longas" role="status">
      {IconAlert}
      <div className="ponto-aviso-longas-corpo">
        <strong>
          {longas.length} jornada(s) fechada(s) com mais de 16 h na equipe. Confira os horários:
        </strong>
        <ul className="ponto-aviso-longas-lista">
          {longas.map((j) => (
            <li key={j.id}>
              {j.nome}, {dataBR(j.data_trabalho)}: {hora(j.entrada_em)} a {hora(j.saida_em)} (
              {duracao((Date.parse(j.saida_em) - Date.parse(j.entrada_em)) / 1000)})
            </li>
          ))}
        </ul>
        <div className="ponto-aviso-longas-acoes">
          {pessoas.map(([id, nome]) => (
            <button key={id} type="button" className="btn btn-secondary btn-sm" onClick={() => onSelecionar(id)}>
              Ver {nome}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

function ResumoParticipante({
  participante,
  participantes,
  presenca,
  banco,
  fechamentos,
  onSelecionar,
}: {
  participante: Participante | null;
  participantes: Participante[];
  presenca: Presenca;
  banco: Banco;
  fechamentos: Fechamento[];
  onSelecionar: (id: string) => void;
}) {
  const nome = participante?.nome ?? 'Participante';
  const espelhosAbertos = fechamentos.filter((f) => f.vigente && !f.assinado_em).length;

  return (
    <section className="ponto-quadro" aria-labelledby="ponto-resumo-pessoa">
      <div className="ponto-quadro-topo">
        <div className="ponto-pessoa-cab">
          <span className="user-avatar" aria-hidden="true">
            {getIniciais(nome)}
          </span>
          <div style={{ minWidth: 0 }}>
            <h2 id="ponto-resumo-pessoa" className="ponto-pessoa-nome">
              {nome}
            </h2>
            <p className="ponto-pessoa-sub">
              {participante?.ativo === false ? 'Ex-participante' : 'Participante ativo'} · meta de 42 h/semana
            </p>
          </div>
        </div>
      </div>

      <div className="ponto-saldo-bloco">
        <span className="ponto-saldo-rotulo">Saldo atual:</span>
        <div className={`ponto-saldo-numero ${sinalSaldo(banco.saldo_atual)}`}>
          <Numero texto={duracao(banco.saldo_atual, true)} />
        </div>
      </div>

      <dl className="ponto-fatos">
        <div className="ponto-fato">
          <dt>Pendentes (&gt; 16 h)</dt>
          <dd className={presenca.pendentes > 0 ? 'ponto-neg' : undefined}>{presenca.pendentes}</dd>
        </div>
        <div className="ponto-fato">
          <dt>A justificar</dt>
          <dd>{banco.a_justificar}</dd>
        </div>
        <div className="ponto-fato">
          <dt>Espelhos sem aceite</dt>
          <dd>{espelhosAbertos}</dd>
        </div>
      </dl>

      {participantes.length > 1 ? (
        <div className="ponto-equipe">
          <p className="ponto-equipe-titulo">Equipe no ponto</p>
          <ul className="ponto-equipe-lista">
            {participantes.map((p) => {
              const selecionado = p.membro_id === participante?.membro_id;
              return (
                <li key={p.membro_id}>
                  <button
                    type="button"
                    className="ponto-equipe-btn"
                    aria-pressed={selecionado}
                    onClick={() => onSelecionar(p.membro_id)}
                  >
                    <span className="ponto-equipe-nome">
                      {p.nome}
                      {p.ativo ? '' : ' (ex)'}
                    </span>
                    <span className="ponto-equipe-selos">
                      {p.pendentes > 0 ? <span className="badge badge-error">{p.pendentes} pendente</span> : null}
                      {p.a_justificar > 0 ? <span className="badge badge-warn">{p.a_justificar} a justificar</span> : null}
                      {p.pendentes === 0 && p.a_justificar === 0 ? (
                        <span className="badge badge-success">Em dia</span>
                      ) : null}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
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
  onLancarDia,
  onCorrigir,
}: {
  presenca: Presenca;
  editor: boolean;
  membroId: string | null;
  onLancarDia: () => void;
  onCorrigir: (jornada: Jornada) => void;
}) {
  const linhas = [
    ...presenca.jornadas.map((j) => ({ data: j.data_trabalho, jornada: j, ref: null })),
    ...presenca.referencias.map((r) => ({ data: r.data, jornada: null, ref: r })),
  ].sort((a, b) => b.data.localeCompare(a.data));

  return (
    <section className="ponto-secao" id="ponto-jornadas" aria-labelledby="ponto-jornadas-titulo">
      <div className="ponto-secao-head">
        <div>
          <h2 id="ponto-jornadas-titulo">Jornadas do mês</h2>
          <p className="ponto-secao-sub">
            {linhas.length === 0
              ? 'Nenhum registro no mês atual.'
              : `${linhas.length} ${linhas.length === 1 ? 'dia registrado' : 'dias registrados'} no período.`}
          </p>
        </div>
        {editor && membroId ? (
          <button type="button" className="btn btn-secondary btn-sm" onClick={onLancarDia}>
            {IconPlus}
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
        <p className="ponto-vazio">Nenhuma jornada no período.</p>
      ) : (
        <div className="ponto-tabela">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Data</th>
                <th scope="col">Entrada</th>
                <th scope="col">Almoço</th>
                <th scope="col">Volta</th>
                <th scope="col">Saída</th>
                <th scope="col" className="num-col">
                  Trabalhado
                </th>
                <th scope="col">Origem</th>
                {editor ? (
                  <th scope="col" className="col-acoes">
                    <span className="sr-only">Ações</span>
                  </th>
                ) : null}
              </tr>
            </thead>
            <tbody>
              {linhas.map(({ data, jornada, ref }) =>
                jornada ? (
                  <tr key={jornada.id}>
                    <td className="tabular ponto-cel-topo">{dataBR(data)}</td>
                    <td className="tabular" data-rotulo="Entrada">
                      {hora(jornada.entrada_em)}
                    </td>
                    <td className="tabular" data-rotulo="Almoço">
                      {hora(jornada.almoco_saida_em)}
                    </td>
                    <td className="tabular" data-rotulo="Volta">
                      {hora(jornada.almoco_volta_em)}
                    </td>
                    <td className="tabular" data-rotulo="Saída">
                      {hora(jornada.saida_em)}
                    </td>
                    <td className="num-col tabular" data-rotulo="Trabalhado">
                      {jornada.estourada ? (
                        <span className="badge badge-error">pendente (&gt; 16 h)</span>
                      ) : jornada.aberta ? (
                        <span className="badge badge-success">aberta</span>
                      ) : (
                        duracao(jornada.segundos)
                      )}
                    </td>
                    <td className="ponto-cel-larga" data-rotulo="Origem">
                      <span className={`badge ${ORIGEM_BADGE[jornada.origem] ?? 'badge-neutral'}`}>
                        {ORIGEM_LABEL[jornada.origem] ?? jornada.origem}
                      </span>
                      {jornada.justificativa ? (
                        <span className="ponto-justificativa">{jornada.justificativa}</span>
                      ) : null}
                    </td>
                    {editor ? (
                      <td className="col-acoes ponto-cel-acoes">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => onCorrigir(jornada)}>
                          Corrigir
                        </button>
                      </td>
                    ) : null}
                  </tr>
                ) : ref ? (
                  <tr key={`ref-${data}`}>
                    <td className="tabular ponto-cel-topo">{dataBR(data)}</td>
                    <td className="tabular" data-rotulo="Entrada">
                      {ref.entrada}
                    </td>
                    <td className="tabular" data-rotulo="Almoço">
                      {ref.almoco_saida ?? '—'}
                    </td>
                    <td className="tabular" data-rotulo="Volta">
                      {ref.almoco_volta ?? '—'}
                    </td>
                    <td className="tabular" data-rotulo="Saída">
                      {ref.saida}
                    </td>
                    <td className="num-col tabular" data-rotulo="Trabalhado">
                      —
                    </td>
                    <td className="ponto-cel-larga" data-rotulo="Origem">
                      <span className="badge badge-neutral">Referência (fora do saldo)</span>
                    </td>
                    {editor ? <td className="col-acoes ponto-cel-acoes" /> : null}
                  </tr>
                ) : null,
              )}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function BancoHoras({ banco }: { banco: Banco }) {
  return (
    <section className="ponto-secao" id="ponto-banco-secao" aria-labelledby="ponto-banco">
      <div className="ponto-secao-head">
        <div>
          <h2 id="ponto-banco">Banco de horas por semana</h2>
          <p className="ponto-secao-sub">Meta de 42 h semanais com saldo acumulado.</p>
        </div>
      </div>

      {banco.semanas.length === 0 ? (
        <p className="ponto-vazio">Nenhuma semana no período.</p>
      ) : (
        <div className="ponto-tabela">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Semana</th>
                <th scope="col" className="num-col">
                  Trabalhado
                </th>
                <th scope="col" className="num-col">
                  Esperado
                </th>
                <th scope="col" className="num-col">
                  Saldo da semana
                </th>
                <th scope="col" className="num-col">
                  Saldo acumulado
                </th>
              </tr>
            </thead>
            <tbody>
              {banco.semanas.map((s) => (
                <tr key={s.semana}>
                  <td className="tabular ponto-cel-topo">
                    {dataBR(s.semana)} a {dataBR(s.fim)}
                  </td>
                  <td className="num-col tabular" data-rotulo="Trabalhado">
                    {duracao(s.trabalhado)}
                  </td>
                  <td className="num-col tabular" data-rotulo="Esperado">
                    {duracao(s.esperado)}
                  </td>
                  <td className="num-col tabular" data-rotulo="Saldo da semana">
                    <span className={sinalClasse(s.delta)}>{duracao(s.delta, true)}</span>
                  </td>
                  <td className="num-col tabular" data-rotulo="Saldo acumulado">
                    <span className={sinalClasse(s.saldo_final)}>{duracao(s.saldo_final, true)}</span>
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
  editor,
  membroId,
  competenciaPadrao,
  ocupado,
  onExecutar,
}: {
  fechamentos: Fechamento[];
  editor: boolean;
  membroId: string | null;
  competenciaPadrao: string;
  ocupado: boolean;
  onExecutar: (acao: () => Promise<unknown>, texto: string) => Promise<void>;
}) {
  const [competencia, setCompetencia] = useState(competenciaPadrao);
  const [ano, mes] = competencia.split('-').map(Number) as [number, number];

  return (
    <section className="ponto-secao" id="ponto-espelho" aria-labelledby="ponto-espelho-titulo">
      <div className="ponto-secao-head">
        <div>
          <h2 id="ponto-espelho-titulo">Espelho mensal</h2>
          <p className="ponto-secao-sub">Fechamento do mês para conferência, aceite e exportação em planilha.</p>
        </div>
      </div>

      <div className="ponto-espelho-controles">
        <label className="field">
          <span className="field-label">Competência</span>
          <input className="input" type="month" value={competencia} onChange={(e) => setCompetencia(e.target.value)} />
        </label>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={ocupado || !ano || !mes}
          onClick={() => void onExecutar(() => baixarExportacao(ano, mes, membroId), 'Exportação gerada.')}
        >
          {IconDownload}
          Exportar XLSX
        </button>
        {editor && membroId ? (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={ocupado || !competencia}
            onClick={() =>
              void onExecutar(() => enviarFechamento(membroId, competencia), 'Espelho enviado para aceite.')
            }
          >
            Enviar espelho
          </button>
        ) : null}
      </div>

      {fechamentos.length === 0 ? (
        <p className="ponto-vazio">Nenhum espelho emitido.</p>
      ) : (
        <div className="ponto-tabela">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Competência</th>
                <th scope="col" className="num-col">
                  Revisão
                </th>
                <th scope="col" className="num-col">
                  Trabalhado
                </th>
                <th scope="col" className="num-col">
                  Saldo das semanas
                </th>
                <th scope="col">Situação</th>
              </tr>
            </thead>
            <tbody>
              {fechamentos.map((f) => (
                <tr key={f.id}>
                  <td className="tabular ponto-cel-topo">{mesBR(f.competencia)}</td>
                  <td className="num-col tabular" data-rotulo="Revisão">
                    {f.revisao}
                  </td>
                  <td className="num-col tabular" data-rotulo="Trabalhado">
                    {duracao(f.segundos_trabalhados)}
                  </td>
                  <td className="num-col tabular" data-rotulo="Saldo das semanas">
                    <span className={sinalClasse(f.saldo_semanal_segundos)}>
                      {duracao(f.saldo_semanal_segundos, true)}
                    </span>
                  </td>
                  <td className="ponto-cel-larga" data-rotulo="Situação">
                    <span
                      className={`badge ${f.assinado_em ? 'badge-success' : f.vigente ? 'badge-warn' : 'badge-neutral'}`}
                    >
                      {f.assinado_em
                        ? `Aceito em ${diaSP(f.assinado_em)}`
                        : !f.vigente
                          ? f.reaberto_em
                            ? 'Reaberto para nova revisão'
                            : 'Substituído'
                          : 'Aguardando aceite'}
                    </span>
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

function AceiteEspelhoDialog({
  fechamento,
  ocupado,
  erro,
  onClose,
  onConfirmar,
}: {
  fechamento: Fechamento;
  ocupado: boolean;
  erro: string | null;
  onClose: () => void;
  onConfirmar: () => void;
}) {
  return (
    <ModalDialog
      open
      title={`Confirmar aceite do espelho de ${mesBR(fechamento.competencia)}`}
      description={`Revisão ${fechamento.revisao}. O aceite confirma os registros deste fechamento mensal.`}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" disabled={ocupado} onClick={onClose}>
            Cancelar
          </button>
          <button type="button" className="btn btn-primary" disabled={ocupado} onClick={onConfirmar}>
            {ocupado ? 'Confirmando…' : 'Confirmar'}
          </button>
        </>
      }
    >
      <p>
        Trabalhado: <strong className="tabular">{duracao(fechamento.segundos_trabalhados)}</strong> · Saldo das
        semanas:{' '}
        <strong className={`tabular ${sinalClasse(fechamento.saldo_semanal_segundos) ?? ''}`}>
          {duracao(fechamento.saldo_semanal_segundos, true)}
        </strong>
      </p>
      <p style={{ marginTop: 8 }}>Confirmar o aceite deste espelho?</p>
      {erro ? (
        <p className="field-error" role="alert" style={{ marginTop: 10 }}>
          {erro}
        </p>
      ) : null}
    </ModalDialog>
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
