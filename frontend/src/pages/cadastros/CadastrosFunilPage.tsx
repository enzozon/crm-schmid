import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ApiError, apiFetch, listUsuarios } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { ModalDialog } from '../../components/ModalDialog';
import { IconCopy, IconLink, IconSearch } from '../../components/Icons';
import { CadastrosSubnav } from '../../components/cadastros/status';
import '../../components/cadastros/cadastros.css';
import './acompanhamento.css';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarCnpj, formatarDataHora } from '../../utils/documentos';

type Schemas = components['schemas'];
export type FunilEtapas = Schemas['FunilEtapas'];
export type EtapaFunil = Schemas['EtapaFunil'];
export type ItemLead = Schemas['ItemLead'];
export type Lead = Schemas['Lead'];
export type StatusLead = Lead['status'];
type Responsavel = Schemas['ResponsavelLead'];

// Spec 020 (T20-6): aba Funil — só gestor e administrativo (o backend também devolve 403).
const PAPEIS_FUNIL = new Set(['gestor', 'administrativo']);
const PERIODOS = [7, 30, 90, 365] as const;
const PERIODO_PADRAO = 30;
const POR_PAGINA = 50;
const DATA_BRASIL = new Intl.DateTimeFormat('sv-SE', { timeZone: 'America/Sao_Paulo' });
const PERCENTUAL = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 });

export const ETAPAS_PORTAL = ['CNPJ e contato', 'Seguradoras', 'Dados', 'Documentos', 'Pagamento e envio'];
export const STATUS_LEAD: Record<StatusLead, string> = {
  a_ligar: 'A ligar',
  liguei: 'Liguei',
  retomou: 'Retomou',
  nao_quer: 'Não quer',
  sem_resposta: 'Sem resposta',
};
const STATUS_ORDEM = Object.keys(STATUS_LEAD) as StatusLead[];
const FAIXAS = ['até 30 s', 'até 2 min', 'até 10 min', 'até 30 min', 'mais de 30 min'];
const NOMES_CAMPO: Record<string, string> = {
  cnpj: 'CNPJ', razao_social: 'Razão social', contato_nome: 'Nome do contato', email: 'E-mail',
  telefone: 'Telefone', whatsapp: 'WhatsApp', susep: 'SUSEP', cep: 'CEP', logradouro: 'Logradouro',
  numero: 'Número', complemento: 'Complemento', bairro: 'Bairro', cidade: 'Cidade', uf: 'UF',
  inscricao_municipal: 'Inscrição municipal', multicalculo: 'Multicálculo', foco: 'Foco',
  producao_ano: 'Produção anual', simples: 'Simples Nacional', aliquota_iss: 'Alíquota de ISS',
  seguradoras: 'Seguradoras', documentos: 'Documentos', banco_codigo: 'Banco', agencia: 'Agência',
  conta: 'Conta', digito: 'Dígito', pix_tipo: 'Tipo de PIX', pix_chave: 'Chave PIX', aceite: 'Consentimento',
  autopreenchimento_falhou: 'Endereço digitado à mão', outro: 'Outro campo',
};
const TIPO_HISTORICO: Record<Schemas['HistoricoLead']['tipo'], string> = {
  status: 'Status', responsavel: 'Responsável', observacao: 'Observação', link: 'Link "continuar" gerado',
  retomada: 'Retomada pelo corretor', conversao: 'Enviou o pedido',
};

export const nomeCampo = (campo: string) => NOMES_CAMPO[campo] ?? campo.replace(/_/g, ' ');

function parametros(filtros: Record<string, unknown>) {
  const params = new URLSearchParams();
  for (const [chave, valor] of Object.entries(filtros)) {
    if (valor !== undefined && valor !== '') params.set(chave, String(valor));
  }
  return params;
}

function ultimosDias(dias: number) {
  const ate = DATA_BRASIL.format(new Date());
  const inicio = new Date(`${ate}T00:00:00Z`);
  inicio.setUTCDate(inicio.getUTCDate() - dias + 1);
  return { de: inicio.toISOString().slice(0, 10), ate };
}

export async function lerFunil(periodo: { de: string; ate: string }, signal?: AbortSignal) {
  const response = await apiFetch(`/cadastros/funil?${parametros(periodo)}`, { signal });
  return (await response.json()) as FunilEtapas;
}

type FiltrosLeads = { status?: StatusLead; responsavel_id?: string; q?: string; pagina: number };

export async function listarLeads(filtros: FiltrosLeads, signal?: AbortSignal) {
  const response = await apiFetch(`/cadastros/leads?${parametros(filtros)}`, { signal });
  return (await response.json()) as Schemas['ListaLeads'];
}

export async function obterLead(id: string, signal?: AbortSignal) {
  const response = await apiFetch(`/cadastros/leads/${encodeURIComponent(id)}`, { signal });
  return (await response.json()) as Lead;
}

export async function atualizarLead(id: string, mudancas: Schemas['AtualizarLead']) {
  const response = await apiFetch(`/cadastros/leads/${encodeURIComponent(id)}`, { method: 'PATCH', body: mudancas });
  return (await response.json()) as Lead;
}

export async function gerarLinkLead(id: string) {
  const response = await apiFetch(`/cadastros/leads/${encodeURIComponent(id)}/link`, { method: 'POST' });
  return (await response.json()) as Schemas['LinkContinuar'];
}

const PILHA = { display: 'grid', gap: 6 } as const;

const pct = (taxa: number | null) => (taxa == null ? '—' : `${PERCENTUAL.format(taxa)}%`);

function duracao(segundos: number | null) {
  if (segundos == null) return '—';
  if (segundos < 60) return `${Math.round(segundos)} s`;
  return `${Math.round(segundos / 60)} min`;
}

function venceEm(dias: number) {
  if (dias <= 0) return 'vence hoje';
  return dias === 1 ? 'vence em 1 dia' : `vence em ${dias} dias`;
}

function Copiar({ valor, rotulo }: { valor: string; rotulo: string }) {
  const [copiado, setCopiado] = useState(false);
  return (
    <button type="button" className="btn btn-ghost btn-sm" aria-label={`Copiar ${rotulo}`}
      onClick={() => navigator.clipboard.writeText(valor).then(() => setCopiado(true), () => setCopiado(false))}>
      {IconCopy}
      <span>{copiado ? 'Copiado' : 'Copiar'}</span>
    </button>
  );
}

function BarraFunil({ etapa }: { etapa: EtapaFunil }) {
  const largura = etapa.entrou ? Math.min(1, etapa.concluiu / etapa.entrou) : 0;
  const totalFaixas = etapa.faixas.reduce((a, b) => a + b, 0);
  return (
    <article className="acomp-kpi" data-etapa={etapa.etapa}>
      <div className="acomp-kpi-head">
        <h3 className="acomp-kpi-label">{etapa.etapa}. {ETAPAS_PORTAL[etapa.etapa - 1] ?? `Etapa ${etapa.etapa}`}</h3>
        <span className="acomp-kpi-tag">{pct(etapa.taxa_conclusao)}</span>
      </div>
      <div className="acomp-kpi-main">
        <span className="acomp-kpi-value">{etapa.entrou} → {etapa.concluiu}</span>
        <span className="acomp-kpi-unit">entrou → concluiu</span>
      </div>
      <div className="acomp-mini-track" aria-hidden="true">
        <span className="acomp-mini-fill" style={{ width: `${Math.round(largura * 100)}%` }} />
      </div>
      <div className="acomp-mini-bars">
        <div className="acomp-mini-row"><span>Saiu</span><strong>{etapa.saiu}</strong></div>
        <div className="acomp-mini-row"><span>Tempo médio</span><strong>{duracao(etapa.segundos_medio)}</strong></div>
        {totalFaixas > 0 && (
          <ul className="funil-faixas" aria-label={`Faixas de tempo da etapa ${etapa.etapa}`}>
            {etapa.faixas.map((total, i) => total > 0 && <li key={FAIXAS[i]}>{FAIXAS[i]}: {total}</li>)}
          </ul>
        )}
        {etapa.ultimos_campos.length > 0 && (
          <>
            <span className="acomp-mini-row"><span>Últimos campos antes de sair</span></span>
            <ol className="funil-campos">
              {etapa.ultimos_campos.map((c) => <li key={c.campo}>{nomeCampo(c.campo)} ({c.total})</li>)}
            </ol>
          </>
        )}
      </div>
    </article>
  );
}

function valorDado(valor: unknown) {
  if (valor == null || valor === '') return '—';
  if (typeof valor === 'boolean') return valor ? 'Sim' : 'Não';
  if (Array.isArray(valor)) return valor.join(', ') || '—';
  return String(valor);
}

function FichaLead({ id, responsaveis, fechar, onUnauthorized, atualizar }: {
  id: string;
  responsaveis: Responsavel[];
  fechar: () => void;
  onUnauthorized: () => void;
  atualizar: () => void;
}) {
  const [lead, setLead] = useState<Lead | null>(null);
  const [falhou, setFalhou] = useState(false);
  const [status, setStatus] = useState<StatusLead>('a_ligar');
  const [responsavel, setResponsavel] = useState('');
  const [observacao, setObservacao] = useState('');
  const [salvando, setSalvando] = useState(false);
  const [mensagem, setMensagem] = useState('');
  const [link, setLink] = useState<Schemas['LinkContinuar'] | null>(null);
  const [confirmarLink, setConfirmarLink] = useState(false);
  const [versao, setVersao] = useState(0);

  const aplicar = (dados: Lead) => {
    setLead(dados);
    setStatus(dados.status);
    setResponsavel(dados.responsavel?.id ?? '');
    setObservacao(dados.observacao ?? '');
  };

  useEffect(() => {
    const controle = new AbortController();
    obterLead(id, controle.signal)
      .then((dados) => {
        if (controle.signal.aborted) return;
        aplicar(dados);
        setFalhou(false);
      })
      .catch((erro: unknown) => {
        if (controle.signal.aborted) return;
        if (erro instanceof ApiError && erro.status === 401) onUnauthorized();
        else setFalhou(true);
      });
    return () => controle.abort();
  }, [id, onUnauthorized, versao]);

  const tratarErro = (erro: unknown, padrao: string) => {
    if (erro instanceof ApiError && erro.status === 401) return onUnauthorized();
    if (erro instanceof ApiError && erro.status === 404) return setMensagem('Este lead não existe mais (apagado pelo corretor ou pelo expurgo).');
    if (erro instanceof ApiError && erro.status === 422) return setMensagem(padrao);
    setMensagem('Não foi possível concluir agora. Tente de novo.');
  };

  async function salvar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (!lead) return;
    // só as chaves que mudaram; null limpa responsável e observação (regra 9)
    const mudancas: Schemas['AtualizarLead'] = {};
    if (status !== lead.status) mudancas.status = status;
    if (responsavel !== (lead.responsavel?.id ?? '')) mudancas.responsavel_id = responsavel || null;
    if (observacao.trim() !== (lead.observacao ?? '')) mudancas.observacao = observacao.trim() || null;
    if (!Object.keys(mudancas).length) return setMensagem('Nada mudou.');
    setSalvando(true);
    setMensagem('');
    try {
      aplicar(await atualizarLead(lead.id, mudancas));
      setVersao((v) => v + 1);
      setMensagem('Alterações salvas.');
      atualizar();
    } catch (erro) {
      tratarErro(erro, 'Confira o responsável e a observação (até 1000 caracteres).');
    } finally {
      setSalvando(false);
    }
  }

  async function gerarLink() {
    if (!lead) return;
    setConfirmarLink(false);
    setMensagem('');
    try {
      setLink(await gerarLinkLead(lead.id));
      setVersao((v) => v + 1);
    } catch (erro) {
      tratarErro(erro, 'Não dá para gerar o link: o lead já virou pedido ou passou de 90 dias sem retomada.');
    }
  }

  const contato = lead && ([
    ['Contato', lead.contato_nome], ['E-mail', lead.email], ['Telefone', lead.telefone], ['WhatsApp', lead.whatsapp],
  ] as const);
  const opcoes = responsaveis.some((r) => r.id === lead?.responsavel?.id) || !lead?.responsavel
    ? responsaveis : [...responsaveis, lead.responsavel];

  return (
    <ModalDialog open size="drawer" title={lead?.razao_social || 'Lead do cadastro'}
      description={lead ? formatarCnpj(lead.cnpj) : undefined} onClose={fechar}
      footer={lead?.pedido_id ? <Link className="btn btn-secondary" to={`/cadastros/pedidos/${lead.pedido_id}`}>Abrir pedido</Link> : undefined}>
      {falhou ? <p role="alert">Não foi possível carregar o lead.</p> : !lead && <p role="status">Carregando lead…</p>}
      {lead && contato && (
        <>
          <p>
            Parou depois da etapa <strong>{lead.etapa_concluida}. {ETAPAS_PORTAL[lead.etapa_concluida - 1]}</strong>
            {lead.convertido ? ' · enviou o pedido' : ` · ${venceEm(lead.expira_em_dias)}`}
          </p>
          <h3>Contato</h3>
          <dl className="funil-dl" style={PILHA}>
            {contato.map(([rotulo, valor]) => (
              <div key={rotulo}>
                <dt>{rotulo}</dt>
                <dd>{valor || '—'}{valor && <Copiar valor={valor} rotulo={rotulo} />}</dd>
              </div>
            ))}
          </dl>
          <h3>Dados salvos</h3>
          {Object.keys(lead.dados).length === 0 ? <p>Nenhum dado além do contato.</p> : (
            <dl className="funil-dl" style={PILHA}>
              {Object.entries(lead.dados).map(([chave, valor]) => (
                <div key={chave}><dt>{nomeCampo(chave)}</dt><dd>{valorDado(valor)}</dd></div>
              ))}
            </dl>
          )}
          <form onSubmit={salvar} className="funil-form" style={PILHA}>
            <label className="acomp-rotulo" htmlFor="lead-status">Status</label>
            <select id="lead-status" className="select" value={status} onChange={(e) => setStatus(e.target.value as StatusLead)}>
              {STATUS_ORDEM.map((s) => <option key={s} value={s}>{STATUS_LEAD[s]}</option>)}
            </select>
            <label className="acomp-rotulo" htmlFor="lead-responsavel">Responsável</label>
            <select id="lead-responsavel" className="select" value={responsavel} onChange={(e) => setResponsavel(e.target.value)}>
              <option value="">Ninguém</option>
              {opcoes.map((r) => <option key={r.id} value={r.id}>{r.nome}</option>)}
            </select>
            <label className="acomp-rotulo" htmlFor="lead-observacao">Observação</label>
            <textarea id="lead-observacao" className="input" rows={3} maxLength={1000} value={observacao}
              onChange={(e) => setObservacao(e.target.value)} />
            <button type="submit" className="btn btn-primary btn-sm" disabled={salvando}>{salvando ? 'Salvando…' : 'Salvar'}</button>
          </form>
          <h3>Link "continuar cadastro"</h3>
          {link ? (
            <div role="status" className="funil-link" style={PILHA}>
              <p><strong>Copie agora: o link aparece só esta vez.</strong> Vale até {formatarDataHora(link.expira_em)}.</p>
              <input className="input" readOnly value={link.link} aria-label="Link continuar cadastro" onFocus={(e) => e.currentTarget.select()} />
              <Copiar valor={link.link} rotulo="link" />
            </div>
          ) : confirmarLink ? (
            <div role="alert" className="funil-link" style={PILHA}>
              <p>Gerar um link novo faz o anterior (da sessão ou de outro link) deixar de valer. Continuar?</p>
              <button type="button" className="btn btn-primary btn-sm" onClick={gerarLink}>Gerar link</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirmarLink(false)}>Cancelar</button>
            </div>
          ) : (
            <button type="button" className="btn btn-secondary btn-sm" disabled={lead.convertido} onClick={() => setConfirmarLink(true)}>
              {IconLink}<span>Gerar link continuar</span>
            </button>
          )}
          <p role="status" aria-live="polite">{mensagem}</p>
          <h3>Histórico</h3>
          {lead.historico.length === 0 ? <p>Nenhum registro no histórico.</p> : (
            <ol className="cad-historico" aria-label="Histórico do lead">
              {lead.historico.slice().reverse().map((h, i) => (
                <li key={`${h.criado_em}-${i}`}>
                  <span>
                    <strong>{TIPO_HISTORICO[h.tipo]}</strong>
                    {h.tipo === 'status' && h.para && `: ${h.de ? `${STATUS_LEAD[h.de as StatusLead] ?? h.de} → ` : ''}${STATUS_LEAD[h.para as StatusLead] ?? h.para}`}
                    {h.tipo === 'observacao' && h.para && `: ${h.para}`}
                    {h.tipo === 'retomada' && h.para && ` (etapa ${h.para})`}
                    {' · '}{h.autor?.nome ?? 'portal'}
                  </span>
                  <span className="cad-hist-quando">{formatarDataHora(h.criado_em)}</span>
                </li>
              ))}
            </ol>
          )}
        </>
      )}
    </ModalDialog>
  );
}

export function CadastrosFunilPage() {
  useDocumentTitle('Funil do cadastro');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const permitido = PAPEIS_FUNIL.has(user?.papel ?? '');
  const [periodo, setPeriodo] = useState<number>(PERIODO_PADRAO);
  const [funil, setFunil] = useState<{ chave: number; dados: FunilEtapas | null; erro: boolean } | null>(null);
  const [filtros, setFiltros] = useState<FiltrosLeads>({ pagina: 1 });
  const [busca, setBusca] = useState('');
  const [versao, setVersao] = useState(0);
  const [leads, setLeads] = useState<{ chave: string; dados: Schemas['ListaLeads'] | null; erro: boolean } | null>(null);
  const [selecionado, setSelecionado] = useState<string | null>(null);
  const [equipe, setEquipe] = useState<Responsavel[]>([]);

  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const chaveFunil = periodo * 1000 + versao;
  useEffect(() => {
    if (!permitido) return;
    const controle = new AbortController();
    lerFunil(ultimosDias(periodo), controle.signal)
      .then((dados) => !controle.signal.aborted && setFunil({ chave: chaveFunil, dados, erro: false }))
      .catch((erro: unknown) => {
        if (controle.signal.aborted) return;
        if (erro instanceof ApiError && erro.status === 401) onUnauthorized();
        else setFunil({ chave: chaveFunil, dados: null, erro: true });
      });
    return () => controle.abort();
  }, [periodo, chaveFunil, permitido, onUnauthorized]);

  const chaveLeads = JSON.stringify([filtros, versao]);
  useEffect(() => {
    if (!permitido) return;
    const controle = new AbortController();
    listarLeads(filtros, controle.signal)
      .then((dados) => !controle.signal.aborted && setLeads({ chave: chaveLeads, dados, erro: false }))
      .catch((erro: unknown) => {
        if (controle.signal.aborted) return;
        if (erro instanceof ApiError && erro.status === 401) onUnauthorized();
        else setLeads({ chave: chaveLeads, dados: null, erro: true });
      });
    return () => controle.abort();
  }, [filtros, chaveLeads, permitido, onUnauthorized]);

  // responsáveis possíveis (D-20-6): gestor e administrativo ativos; /usuarios é só do gestor
  useEffect(() => {
    if (user?.papel !== 'gestor') return;
    const controle = new AbortController();
    listUsuarios(controle.signal)
      .then((lista) => !controle.signal.aborted && setEquipe(lista
        .filter((u) => PAPEIS_FUNIL.has(u.papel) && u.ativo && !u.pendente)
        .map((u) => ({ id: u.id, nome: u.nome || u.email }))))
      .catch(() => undefined);
    return () => controle.abort();
  }, [user?.papel]);

  if (!permitido) {
    return (
      <AppShell sectionTitle="Cadastros" wide>
        <div className="acomp-pagina">
          <h1 className="page-title">Funil do cadastro</h1>
          <p role="alert">Você não tem acesso a esta área.</p>
        </div>
      </AppShell>
    );
  }

  const carregandoFunil = funil?.chave !== chaveFunil;
  const carregandoLeads = leads?.chave !== chaveLeads;
  const itens = leads?.dados?.itens ?? [];
  const vistos = new Map<string, Responsavel>();
  if (user && user.papel !== 'gestor') vistos.set(user.id, { id: user.id, nome: user.nome || 'Eu' });
  for (const r of equipe) vistos.set(r.id, r);
  for (const item of itens) if (item.responsavel) vistos.set(item.responsavel.id, item.responsavel);
  const responsaveis = [...vistos.values()].sort((a, b) => a.nome.localeCompare(b.nome));
  const paginaFinal = Math.max(1, Math.ceil((leads?.dados?.total ?? 0) / POR_PAGINA));
  const estoque = funil?.dados?.leads;
  const filtrar = (mudanca: Partial<FiltrosLeads>) => setFiltros((atual) => ({ ...atual, ...mudanca, pagina: 1 }));

  return (
    <AppShell sectionTitle="Cadastros" wide>
      <div className="acomp-pagina">
        <header className="acomp-cabecalho">
          <h1 className="page-title">Funil do cadastro</h1>
          <p className="page-desc">Em que etapa as corretoras param no portal e quem deixou o contato para a equipe ligar.</p>
        </header>
        <CadastrosSubnav />
        <section className="acomp-controles" aria-label="Período do funil">
          <div className="acomp-filtros">
            <div className="acomp-campo">
              <span className="acomp-rotulo" id="funil-periodo">Período</span>
              <div className="acomp-segmentado" role="group" aria-labelledby="funil-periodo">
                {PERIODOS.map((dias) => (
                  <button type="button" key={dias} aria-pressed={periodo === dias} onClick={() => setPeriodo(dias)}>{dias}d</button>
                ))}
              </div>
            </div>
            {estoque && (
              <div className="acomp-resumo">
                {estoque.total} lead{estoque.total === 1 ? '' : 's'} em aberto
                {STATUS_ORDEM.filter((s) => estoque.por_status[s]).map((s) => ` · ${STATUS_LEAD[s]}: ${estoque.por_status[s]}`).join('')}
              </div>
            )}
          </div>
        </section>
        {carregandoFunil ? <p role="status">Carregando funil…</p> : funil?.erro ? (
          <div role="alert">
            <p>Não foi possível carregar o funil.</p>
            <button type="button" className="btn btn-secondary" onClick={() => setVersao((v) => v + 1)}>Tentar novamente</button>
          </div>
        ) : funil?.dados && (
          funil.dados.etapas.every((e) => !e.entrou && !e.concluiu)
            ? <p className="acomp-vazio">Nenhum acesso ao cadastro no período.</p>
            : (
              <section className="acomp-kpis" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))' }} aria-label="Funil por etapa">
                {funil.dados.etapas.map((etapa) => <BarraFunil key={etapa.etapa} etapa={etapa} />)}
              </section>
            )
        )}

        <section className="acomp-controles" aria-label="Filtros dos leads">
          <h2 className="acomp-kpi-label">Leads</h2>
          <div className="acomp-filtros">
            <form className="acomp-campo acomp-campo-busca" role="search" onSubmit={(e) => {
              e.preventDefault();
              filtrar({ q: busca.trim() || undefined });
            }}>
              <label className="acomp-rotulo" htmlFor="funil-busca">Corretora ou CNPJ</label>
              <div className="acomp-busca">
                {IconSearch}
                <input className="input" id="funil-busca" type="search" value={busca} maxLength={200}
                  placeholder="Razão social ou CNPJ…" onChange={(e) => setBusca(e.target.value)} />
              </div>
            </form>
            <div className="acomp-campo">
              <label className="acomp-rotulo" htmlFor="funil-status">Status</label>
              <select id="funil-status" className="select" value={filtros.status ?? ''}
                onChange={(e) => filtrar({ status: (e.target.value || undefined) as StatusLead | undefined })}>
                <option value="">Todos</option>
                {STATUS_ORDEM.map((s) => <option key={s} value={s}>{STATUS_LEAD[s]}</option>)}
              </select>
            </div>
            <div className="acomp-campo">
              <label className="acomp-rotulo" htmlFor="funil-responsavel">Responsável</label>
              <select id="funil-responsavel" className="select" value={filtros.responsavel_id ?? ''}
                onChange={(e) => filtrar({ responsavel_id: e.target.value || undefined })}>
                <option value="">Todos</option>
                {responsaveis.map((r) => <option key={r.id} value={r.id}>{r.nome}</option>)}
              </select>
            </div>
          </div>
        </section>
        {carregandoLeads ? <p role="status">Carregando leads…</p> : leads?.erro ? (
          <div role="alert">
            <p>Não foi possível carregar os leads.</p>
            <button type="button" className="btn btn-secondary" onClick={() => setVersao((v) => v + 1)}>Tentar novamente</button>
          </div>
        ) : itens.length === 0 ? (
          <p className="acomp-vazio">Nenhum lead encontrado.</p>
        ) : (
          <div className="table-scroll">
            <table className="data-table cad-tabela">
              <thead>
                <tr>
                  <th scope="col">Corretora</th><th scope="col">Contato</th><th scope="col">Parou em</th>
                  <th scope="col">Status</th><th scope="col">Responsável</th><th scope="col">Última retomada</th>
                </tr>
              </thead>
              <tbody>
                {itens.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelecionado(item.id)}>
                        {item.razao_social || formatarCnpj(item.cnpj)}
                      </button>
                      <div>{formatarCnpj(item.cnpj)}{item.tentativas > 1 && ` · ${item.tentativas} tentativas`}</div>
                    </td>
                    <td>{item.contato_nome || '—'}<div>{item.whatsapp || item.telefone || item.email || ''}</div></td>
                    <td>{item.etapa_concluida}. {ETAPAS_PORTAL[item.etapa_concluida - 1]}</td>
                    <td>{STATUS_LEAD[item.status]}{item.convertido && ' · enviou o pedido'}</td>
                    <td>{item.responsavel?.nome ?? '—'}</td>
                    <td>{formatarDataHora(item.retomado_em)}{!item.convertido && <div>{venceEm(item.expira_em_dias)}</div>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {paginaFinal > 1 && (
          <nav className="acomp-paginacao" aria-label="Paginação dos leads">
            <button className="btn btn-secondary btn-sm" disabled={filtros.pagina <= 1} type="button"
              onClick={() => setFiltros({ ...filtros, pagina: filtros.pagina - 1 })}>Anterior</button>
            <span>Página {filtros.pagina} de {paginaFinal}</span>
            <button className="btn btn-secondary btn-sm" disabled={filtros.pagina >= paginaFinal} type="button"
              onClick={() => setFiltros({ ...filtros, pagina: filtros.pagina + 1 })}>Próxima</button>
          </nav>
        )}
      </div>
      {selecionado && (
        <FichaLead key={selecionado} id={selecionado} responsaveis={responsaveis} onUnauthorized={onUnauthorized}
          fechar={() => setSelecionado(null)} atualizar={() => setVersao((v) => v + 1)} />
      )}
    </AppShell>
  );
}
