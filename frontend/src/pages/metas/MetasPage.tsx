import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { hojeSP } from '../ponto/api';
import {
  apagarAtividade,
  cancelarDesafio,
  centavos,
  criarDesafio,
  criarMeta,
  editarDesafio,
  editarMeta,
  inativarMeta,
  lerConfiguracao,
  lerRelatorio,
  mesBR,
  reais,
  registrarAtividade,
  type Atividade,
  type Configuracao,
  type Desafio,
  type FiltroRelatorio,
  type Linha,
  type Periodo,
  type Progresso,
  type Relatorio,
  type Visao,
} from './api';

type Segmento = components['schemas']['ResultadoSeguradora'];

const VISOES: Record<Visao, { titulo: string; desc: string }> = {
  minhas: {
    titulo: 'Minhas metas',
    desc: 'Seu resultado por seguradora, desafios, recorrência de contatos e visitas e o registro de atividades.',
  },
  equipe: { titulo: 'Equipe', desc: 'Resultado de cada comercial na competência. O editor cria e ajusta metas e desafios.' },
  historico: { titulo: 'Histórico', desc: 'Resultados de competências anteriores, só para consulta.' },
  relatorio: { titulo: 'Relatório mensal', desc: 'Fechamento da competência: abre no último mês encerrado.' },
};

const PERIODO_LABEL: Record<Periodo, string> = { mes: 'Mês', semana: 'Semana', dia: 'Dia' };
const DESAFIO_LABEL: Record<Desafio['tipo'], string> = { sale: 'Venda', contact: 'Contato', check: 'Check' };
const ATIVIDADE_LABEL: Record<Atividade['tipo'], string> = { contact: 'Contato', visit: 'Visita', check: 'Check' };
const COR_BADGE: Record<string, string> = {
  verde: 'badge-success',
  amarelo: 'badge-warn',
  laranja: 'badge-warn',
  vermelho: 'badge-error',
};
const ESTADO_BADGE: Record<string, string> = {
  Aberto: 'badge-success',
  'Em fechamento': 'badge-warn',
  Fechado: 'badge-neutral',
};

function dataBR(iso: string): string {
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

function mensagem(e: unknown): string {
  if (e instanceof ApiError) return e.detail ?? e.message;
  return 'Não foi possível salvar. Tente de novo.';
}

const alvoDesafio = (d: Pick<Progresso, 'tipo'>, v: number) => (d.tipo === 'sale' ? reais(v) : String(v));

type Edicao =
  | { tipo: 'meta'; linha: Linha; segmento?: Segmento }
  | { tipo: 'desafio'; linha: Linha; desafio?: Progresso }
  | { tipo: 'inativar'; linha: Linha; segmento: Segmento }
  | { tipo: 'cancelar'; linha: Linha; desafio: Progresso };

export function MetasPage({ visao }: { visao: Visao }) {
  const { titulo, desc } = VISOES[visao];
  useDocumentTitle(titulo);
  const { clearSession } = useAuth();
  const { navigate } = useRouter();
  const [cfg, setCfg] = useState<Configuracao | null>(null);
  const [rel, setRel] = useState<Relatorio | null>(null);
  const [estado, setEstado] = useState<'carregando' | 'ok' | 'sem-acesso' | 'erro'>('carregando');
  const [filtro, setFiltro] = useState<FiltroRelatorio>({ periodo: 'mes' });
  const [reload, setReload] = useState(0);
  const [aviso, setAviso] = useState<{ tipo: 'ok' | 'erro'; texto: string } | null>(null);
  const [edicao, setEdicao] = useState<Edicao | null>(null);

  const sair = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const c = new AbortController();
    Promise.all([lerConfiguracao(c.signal), lerRelatorio(visao, filtro, c.signal)])
      .then(([conf, r]) => {
        setCfg(conf);
        setRel(r);
        setEstado('ok');
      })
      .catch((e: unknown) => {
        if (e instanceof DOMException && e.name === 'AbortError') return;
        if (e instanceof ApiError && e.status === 401) return sair();
        setEstado(e instanceof ApiError && (e.status === 403 || e.status === 404) ? 'sem-acesso' : 'erro');
      });
    return () => c.abort();
  }, [visao, filtro, reload, sair]);

  const mudar = (f: Partial<FiltroRelatorio>) => {
    setEstado('carregando');
    setFiltro((atual) => ({ ...atual, ...f }));
  };

  /** Executa a escrita, avisa e recarrega o relatório; devolve false se falhou. */
  const executar = async (
    acao: () => Promise<unknown>,
    texto: string,
    onErro?: (msg: string) => void,
  ): Promise<boolean> => {
    setAviso(null);
    try {
      await acao();
      setAviso({ tipo: 'ok', texto });
      setReload((k) => k + 1);
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) sair();
      else if (onErro) onErro(mensagem(e));
      else setAviso({ tipo: 'erro', texto: mensagem(e) });
      return false;
    }
  };

  const aberto = rel?.estado === 'Aberto';
  const editor = cfg?.editor === true && visao === 'equipe' && aberto;
  // O titular ajusta a própria meta no mês aberto (PATCH); criar e inativar são do editor.
  const titularEdita = visao === 'minhas' && aberto;
  const nomeSeg = (codigo: string) => cfg?.seguradoras.find((s) => s.codigo === codigo)?.nome ?? codigo;

  return (
    <AppShell sectionTitle="Metas e ponto" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">{titulo}</h1>
          <p className="page-desc">{desc}</p>
        </div>
      </div>

      {aviso ? (
        <div className={aviso.tipo === 'ok' ? 'alert alert-success' : 'alert alert-error'} role="alert">
          {aviso.tipo === 'erro' ? IconAlert : null}
          <span>{aviso.texto}</span>
        </div>
      ) : null}

      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: 16 }}>
        <label className="field">
          <span className="field-label">Competência</span>
          <input
            className="input"
            type="month"
            value={(filtro.competencia ?? rel?.competencia ?? '').slice(0, 7)}
            onChange={(e) => mudar({ competencia: e.target.value ? `${e.target.value}-01` : null, data: null })}
          />
        </label>
        <label className="field">
          <span className="field-label">Período</span>
          <select
            className="select"
            value={filtro.periodo}
            onChange={(e) => mudar({ periodo: e.target.value as Periodo })}
          >
            {(Object.keys(PERIODO_LABEL) as Periodo[]).map((p) => (
              <option key={p} value={p}>
                {PERIODO_LABEL[p]}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="field-label">Data de referência</span>
          <input
            className="input"
            type="date"
            value={filtro.data ?? rel?.data ?? ''}
            onChange={(e) => mudar({ data: e.target.value || null })}
          />
        </label>
        {rel ? (
          <span className={`badge ${ESTADO_BADGE[rel.estado] ?? 'badge-neutral'}`}>
            {mesBR(rel.competencia)} · {rel.estado}
          </span>
        ) : null}
      </div>

      {estado === 'sem-acesso' ? (
        <div className="empty-state">
          <h2 className="empty-title">Sem acesso às metas</h2>
          <p className="empty-desc">Estas telas são do editor de metas e de quem tem código comercial ativo.</p>
        </div>
      ) : estado === 'erro' ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>Não foi possível carregar as metas.</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setEstado('carregando');
              setReload((k) => k + 1);
            }}
          >
            Tentar novamente
          </button>
        </div>
      ) : estado === 'carregando' || !rel || !cfg ? (
        <div className="empty-state" role="status" aria-live="polite">
          <p className="empty-desc">Carregando metas…</p>
        </div>
      ) : (
        <>
          {visao === 'minhas' && cfg.codigo_comercial && aberto ? (
            <NovaAtividade desafios={rel.linhas[0]?.desafios ?? []} executar={executar} />
          ) : null}
          {rel.linhas.length === 0 ? (
            <div className="empty-state">
              <h2 className="empty-title">Nenhum resultado</h2>
              <p className="empty-desc">Não há comerciais com meta, venda ou acumulado nesta competência.</p>
            </div>
          ) : (
            rel.linhas.map((l) => (
              <section className="surface-card" key={l.usuario_id} aria-label={l.nome}>
                <h2 className="surface-card-title">{l.nome}</h2>
                <div className="detail-grid">
                  <Item rotulo="Realizado no período" valor={reais(l.realizado)} />
                  {l.comissao != null ? <Item rotulo="Comissão de metas (mês)" valor={reais(l.comissao)} /> : null}
                  {l.recorrencias.map((r) => (
                    <Item
                      key={r.tipo}
                      rotulo={r.tipo === 'contact' ? 'Contatos do dia' : 'Visitas da semana'}
                      valor={`${r.realizado} de ${r.alvo}`}
                    />
                  ))}
                  <Item
                    rotulo="Atividades no período"
                    valor={
                      (Object.keys(ATIVIDADE_LABEL) as Atividade['tipo'][])
                        .map((t) => `${ATIVIDADE_LABEL[t]}: ${l.atividades_periodo[t] ?? 0}`)
                        .join(' · ')
                    }
                  />
                </div>

                <Segmentos
                  linha={l}
                  periodo={filtro.periodo ?? 'mes'}
                  nomeSeg={nomeSeg}
                  editor={editor}
                  titularEdita={titularEdita}
                  onEditar={setEdicao}
                />

                <Desafios linha={l} editor={editor} onEditar={setEdicao} />

                {editor ? (
                  <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEdicao({ tipo: 'meta', linha: l })}>
                      Nova meta para {l.nome}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setEdicao({ tipo: 'desafio', linha: l })}
                    >
                      Novo desafio para {l.nome}
                    </button>
                  </div>
                ) : null}
              </section>
            ))
          )}
        </>
      )}

      {edicao && rel && cfg ? (
        <EdicaoModal
          key={`${edicao.tipo}-${edicao.linha.usuario_id}`}
          edicao={edicao}
          competencia={rel.competencia}
          seguradoras={cfg.seguradoras}
          onFechar={() => setEdicao(null)}
          executar={executar}
        />
      ) : null}
    </AppShell>
  );
}

function Item({ rotulo, valor }: { rotulo: string; valor: string }) {
  return (
    <div className="detail-meta-item">
      <span className="detail-meta-label">{rotulo}</span>
      <span className="tabular">{valor}</span>
    </div>
  );
}

function Segmentos({
  linha,
  periodo,
  nomeSeg,
  editor,
  titularEdita,
  onEditar,
}: {
  linha: Linha;
  periodo: Periodo;
  nomeSeg: (codigo: string) => string;
  editor: boolean;
  titularEdita: boolean;
  onEditar: (e: Edicao) => void;
}) {
  if (linha.seguradoras.length === 0) return <p className="surface-card-desc">Sem metas nem vendas na competência.</p>;
  return (
    <div className="table-scroll">
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">Seguradora</th>
            <th scope="col">Meta mensal</th>
            <th scope="col">Alvo ({PERIODO_LABEL[periodo].toLowerCase()})</th>
            <th scope="col">Realizado</th>
            <th scope="col">Atingido</th>
            {editor || titularEdita ? <th scope="col">Ações</th> : null}
          </tr>
        </thead>
        <tbody>
          {linha.seguradoras.map((s) => (
            <tr key={s.seguradora_codigo}>
              <td>
                {nomeSeg(s.seguradora_codigo)}
                {Object.keys(s.produtos).length > 0 ? (
                  <div className="surface-card-desc">
                    {Object.entries(s.produtos)
                      .map(([p, v]) => `${p}: ${reais(v)}`)
                      .join(' · ')}
                  </div>
                ) : null}
              </td>
              <td className="tabular">{s.meta_id ? reais(s.mensal) : '—'}</td>
              <td className="tabular">{s.meta_id ? reais(s.alvo) : '—'}</td>
              <td className="tabular">{reais(s.realizado)}</td>
              <td>
                <span className={`badge ${COR_BADGE[s.cor] ?? 'badge-neutral'}`}>
                  {s.percentual != null ? `${s.percentual.replace('.', ',')}%` : s.cor}
                </span>
              </td>
              {editor || titularEdita ? (
                <td>
                  {s.meta_id ? (
                    <span style={{ display: 'flex', gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        aria-label={`Editar meta ${nomeSeg(s.seguradora_codigo)} de ${linha.nome}`}
                        onClick={() => onEditar({ tipo: 'meta', linha, segmento: s })}
                      >
                        Editar
                      </button>
                      {editor ? (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          aria-label={`Inativar meta ${nomeSeg(s.seguradora_codigo)} de ${linha.nome}`}
                          onClick={() => onEditar({ tipo: 'inativar', linha, segmento: s })}
                        >
                          Inativar
                        </button>
                      ) : null}
                    </span>
                  ) : null}
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Desafios({ linha, editor, onEditar }: { linha: Linha; editor: boolean; onEditar: (e: Edicao) => void }) {
  if (linha.desafios.length === 0) return null;
  return (
    <>
      <h3 className="surface-card-title">Desafios</h3>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">Tipo</th>
              <th scope="col">Período</th>
              <th scope="col">Alvo</th>
              <th scope="col">Realizado</th>
              {editor ? <th scope="col">Ações</th> : null}
            </tr>
          </thead>
          <tbody>
            {linha.desafios.map((d) => (
              <tr key={d.id}>
                <td>{DESAFIO_LABEL[d.tipo as Desafio['tipo']] ?? d.tipo}</td>
                <td className="tabular">
                  {dataBR(d.starts_on)} a {dataBR(d.ends_on)}
                </td>
                <td className="tabular">{alvoDesafio(d, d.alvo)}</td>
                <td className="tabular">{alvoDesafio(d, d.realizado)}</td>
                {editor ? (
                  <td>
                    <span style={{ display: 'flex', gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        aria-label={`Editar desafio de ${linha.nome} de ${dataBR(d.starts_on)}`}
                        onClick={() => onEditar({ tipo: 'desafio', linha, desafio: d })}
                      >
                        Editar
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        aria-label={`Cancelar desafio de ${linha.nome} de ${dataBR(d.starts_on)}`}
                        onClick={() => onEditar({ tipo: 'cancelar', linha, desafio: d })}
                      >
                        Cancelar
                      </button>
                    </span>
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

type Executar = (acao: () => Promise<unknown>, texto: string, onErro?: (msg: string) => void) => Promise<boolean>;

function EdicaoModal({
  edicao,
  competencia,
  seguradoras,
  onFechar,
  executar,
}: {
  edicao: Edicao;
  competencia: string;
  seguradoras: Configuracao['seguradoras'];
  onFechar: () => void;
  executar: Executar;
}) {
  const { linha } = edicao;
  const desafio = edicao.tipo === 'desafio' ? edicao.desafio : undefined;
  const segmento = edicao.tipo === 'meta' ? edicao.segmento : undefined;
  const [f, setF] = useState({
    seguradora: '',
    mensal: segmento ? (segmento.mensal / 100).toFixed(2).replace('.', ',') : '',
    divisor: '',
    tipo: (desafio?.tipo ?? 'sale') as Desafio['tipo'],
    starts_on: desafio?.starts_on ?? '',
    ends_on: desafio?.ends_on ?? '',
    alvo: desafio ? (desafio.tipo === 'sale' ? (desafio.alvo / 100).toFixed(2).replace('.', ',') : String(desafio.alvo)) : '',
  });
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const campo = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((v) => ({ ...v, [k]: e.target.value }));

  const enviar = async (e?: FormEvent) => {
    e?.preventDefault();
    setErro(null);
    let acao: () => Promise<unknown>;
    let texto: string;
    if (edicao.tipo === 'inativar') {
      acao = () => inativarMeta(edicao.segmento.meta_id ?? '', competencia);
      texto = 'Meta inativada.';
    } else if (edicao.tipo === 'cancelar') {
      acao = () => cancelarDesafio(edicao.desafio.id);
      texto = 'Desafio cancelado.';
    } else if (edicao.tipo === 'meta') {
      const mensal = centavos(f.mensal);
      const divisor = f.divisor ? Number(f.divisor) : null;
      if (mensal === null) return setErro('Informe a meta mensal em reais (ex.: 150.000,00).');
      if (divisor !== null && !(Number.isInteger(divisor) && divisor > 0 && divisor <= 366))
        return setErro('O divisor é um número de dias entre 1 e 366.');
      if (segmento?.meta_id) {
        const id = segmento.meta_id;
        // Meta herdada de mês anterior recebe revisão na competência consultada.
        acao = () => editarMeta(id, { competencia, mensal, ...(divisor ? { divisor } : {}) });
        texto = 'Meta atualizada.';
      } else {
        if (!f.seguradora) return setErro('Escolha a seguradora.');
        if (!divisor) return setErro('Informe o divisor (dias da meta diária).');
        acao = () =>
          criarMeta({ usuario_id: linha.usuario_id, competencia, seguradora_codigo: f.seguradora, mensal, divisor });
        texto = 'Meta criada.';
      }
    } else {
      const alvo = f.tipo === 'sale' ? centavos(f.alvo) : /^\d+$/.test(f.alvo) ? Number(f.alvo) : null;
      if (!alvo) return setErro(f.tipo === 'sale' ? 'Informe o alvo em reais.' : 'Informe o alvo (quantidade).');
      if (!f.starts_on || !f.ends_on || f.ends_on < f.starts_on) return setErro('Informe um período válido.');
      if (desafio) {
        acao = () => editarDesafio(desafio.id, { starts_on: f.starts_on, ends_on: f.ends_on, alvo });
        texto = 'Desafio atualizado.';
      } else {
        acao = () =>
          criarDesafio({ usuario_id: linha.usuario_id, tipo: f.tipo, starts_on: f.starts_on, ends_on: f.ends_on, alvo });
        texto = 'Desafio criado.';
      }
    }
    setEnviando(true);
    // Erro da API fica dentro do modal; o aviso da página estaria atrás dele.
    const ok = await executar(acao, texto, setErro);
    setEnviando(false);
    if (ok) onFechar();
  };

  const confirmacao = edicao.tipo === 'inativar' || edicao.tipo === 'cancelar';
  const titulo = {
    meta: segmento ? `Editar meta de ${linha.nome}` : `Nova meta para ${linha.nome}`,
    desafio: desafio ? `Editar desafio de ${linha.nome}` : `Novo desafio para ${linha.nome}`,
    inativar: `Inativar meta de ${linha.nome}`,
    cancelar: `Cancelar desafio de ${linha.nome}`,
  }[edicao.tipo];

  return (
    <ModalDialog
      open
      title={titulo}
      description={`Competência ${mesBR(competencia)}.`}
      onClose={onFechar}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onFechar}>
            Voltar
          </button>
          <button type="button" className="btn btn-primary" disabled={enviando} onClick={() => void enviar()}>
            {enviando ? 'Salvando…' : confirmacao ? 'Confirmar' : 'Salvar'}
          </button>
        </>
      }
    >
      {edicao.tipo === 'inativar' ? (
        <p>A meta deixa de valer a partir desta competência; os meses anteriores ficam no histórico.</p>
      ) : edicao.tipo === 'cancelar' ? (
        <p>O desafio é cancelado e não aceita novos lançamentos; as atividades já lançadas são preservadas.</p>
      ) : (
        <form className="form-stack" onSubmit={(e) => void enviar(e)} noValidate>
          {edicao.tipo === 'meta' ? (
            <>
              {segmento ? null : (
                <label className="field">
                  <span className="field-label">Seguradora</span>
                  <select className="select" value={f.seguradora} onChange={campo('seguradora')}>
                    <option value="">Escolha…</option>
                    {seguradoras.map((s) => (
                      <option key={s.codigo} value={s.codigo}>
                        {s.nome}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="field">
                <span className="field-label">Meta mensal (R$)</span>
                <input className="input" inputMode="decimal" value={f.mensal} onChange={campo('mensal')} />
              </label>
              <label className="field">
                <span className="field-label">{segmento ? 'Divisor (vazio mantém o atual)' : 'Divisor (dias)'}</span>
                <input className="input" inputMode="numeric" value={f.divisor} onChange={campo('divisor')} />
              </label>
            </>
          ) : (
            <>
              {desafio ? null : (
                <label className="field">
                  <span className="field-label">Tipo do desafio</span>
                  <select className="select" value={f.tipo} onChange={campo('tipo')}>
                    {(Object.keys(DESAFIO_LABEL) as Desafio['tipo'][]).map((t) => (
                      <option key={t} value={t}>
                        {DESAFIO_LABEL[t]}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="field">
                <span className="field-label">Início</span>
                <input className="input" type="date" value={f.starts_on} onChange={campo('starts_on')} />
              </label>
              <label className="field">
                <span className="field-label">Fim</span>
                <input className="input" type="date" value={f.ends_on} onChange={campo('ends_on')} />
              </label>
              <label className="field">
                <span className="field-label">{f.tipo === 'sale' ? 'Alvo (R$)' : 'Alvo (quantidade)'}</span>
                <input className="input" inputMode="decimal" value={f.alvo} onChange={campo('alvo')} />
              </label>
            </>
          )}
        </form>
      )}
      {erro ? (
        <p className="field-error" role="alert">
          {erro}
        </p>
      ) : null}
    </ModalDialog>
  );
}

function NovaAtividade({ desafios, executar }: { desafios: Progresso[]; executar: Executar }) {
  const vazia = { tipo: 'contact' as Atividade['tipo'], data: hojeSP(), corretora: '', desafio_id: '', observacao: '' };
  const [a, setA] = useState(vazia);
  const [feitas, setFeitas] = useState<{ id: string; texto: string }[]>([]);
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  // Contato e check podem contar para desafio do mesmo tipo; visita não tem desafio.
  const elegiveis = desafios.filter((d) => d.tipo === a.tipo);

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    setErro(null);
    if (a.tipo !== 'check' && !a.corretora.trim()) return setErro('Informe a corretora.');
    if (a.tipo === 'check' && !a.desafio_id) return setErro('Escolha o desafio do check.');
    const corpo: Atividade = {
      tipo: a.tipo,
      data: a.data,
      corretora: a.tipo === 'check' ? '' : a.corretora.trim(),
      desafio_id: a.desafio_id || null,
      observacao: a.observacao.trim() || null,
    };
    setEnviando(true);
    let id = '';
    const ok = await executar(async () => {
      id = await registrarAtividade(corpo);
    }, 'Atividade registrada.');
    setEnviando(false);
    if (ok) {
      const texto = `${ATIVIDADE_LABEL[corpo.tipo]} em ${dataBR(corpo.data)}${corpo.corretora ? ` · ${corpo.corretora}` : ''}`;
      setFeitas((l) => [{ id, texto }, ...l]);
      setA({ ...vazia, tipo: a.tipo, data: a.data });
    }
  };

  const desfazer = async (id: string) => {
    if (await executar(() => apagarAtividade(id), 'Atividade apagada.')) setFeitas((l) => l.filter((x) => x.id !== id));
  };

  return (
    <section className="surface-card" aria-labelledby="metas-atividade">
      <h2 className="surface-card-title" id="metas-atividade">
        Registrar atividade
      </h2>
      <p className="surface-card-desc">Contatos, visitas e checks do mês aberto, até hoje.</p>
      <form className="form-stack" onSubmit={(e) => void enviar(e)} noValidate>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <label className="field">
            <span className="field-label">Atividade</span>
            <select
              className="select"
              value={a.tipo}
              onChange={(e) => setA((v) => ({ ...v, tipo: e.target.value as Atividade['tipo'], desafio_id: '' }))}
            >
              {(Object.keys(ATIVIDADE_LABEL) as Atividade['tipo'][]).map((t) => (
                <option key={t} value={t}>
                  {ATIVIDADE_LABEL[t]}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">Data</span>
            <input
              className="input"
              type="date"
              max={hojeSP()}
              value={a.data}
              onChange={(e) => setA((v) => ({ ...v, data: e.target.value }))}
            />
          </label>
          {a.tipo !== 'check' ? (
            <label className="field">
              <span className="field-label">Corretora</span>
              <input
                className="input"
                maxLength={200}
                value={a.corretora}
                onChange={(e) => setA((v) => ({ ...v, corretora: e.target.value }))}
              />
            </label>
          ) : null}
          {elegiveis.length > 0 ? (
            <label className="field">
              <span className="field-label">Desafio</span>
              <select
                className="select"
                value={a.desafio_id}
                onChange={(e) => setA((v) => ({ ...v, desafio_id: e.target.value }))}
              >
                <option value="">{a.tipo === 'check' ? 'Escolha…' : 'Nenhum (rotina)'}</option>
                {elegiveis.map((d) => (
                  <option key={d.id} value={d.id}>
                    {dataBR(d.starts_on)} a {dataBR(d.ends_on)}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label className="field">
            <span className="field-label">Observação</span>
            <input
              className="input"
              maxLength={500}
              value={a.observacao}
              onChange={(e) => setA((v) => ({ ...v, observacao: e.target.value }))}
            />
          </label>
          <button type="submit" className="btn btn-primary btn-sm" disabled={enviando}>
            Registrar
          </button>
        </div>
        {erro ? (
          <p className="field-error" role="alert">
            {erro}
          </p>
        ) : null}
      </form>
      {feitas.length > 0 ? (
        <ul className="form-stack" aria-label="Registradas agora">
          {feitas.map((x) => (
            <li key={x.id} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <span>{x.texto}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                aria-label={`Desfazer ${x.texto}`}
                onClick={() => void desfazer(x.id)}
              >
                Desfazer
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
