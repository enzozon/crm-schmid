import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { lerConfiguracao, reais, type Configuracao } from '../metas/api';

type Posicao = components['schemas']['PosicaoJustos'];
type Consulta = components['schemas']['ConsultaJustos'];
type Titular = components['schemas']['TitularJustos'];
type Publicacao = components['schemas']['PublicacaoJustos'];
type Manual = components['schemas']['LancamentoManualJustos'];
type Coleta = components['schemas']['ColetaJustos'];
type Pendencias = components['schemas']['PendenciasJustos'];

const LIMITE = 2 * 1024 * 1024;
const SEM_VOLTA = 'Mês em fechamento que ficar zerado não volta depois do dia 1.';
const ACIMA_DO_LIMITE = 'O arquivo passa do limite de 2 MiB. Nada foi importado.';

const MOTIVO = {
  lancamento_manual: 'tem lançamento manual',
  outro_titular: 'publicado para outro titular; despublique antes',
} satisfies Record<Publicacao['competencias_puladas'][number]['motivo'], string>;
const TIPO = { venda: 'Venda', acumulado: 'Acumulado' } satisfies Record<Manual['tipo'], string>;

const PENDENCIA = {
  anuais_sem_parcela_1: 'Anuais de 2026 sem a parcela 1 (fora das Metas)',
  mensais_sem_cobranca: 'Mensais sem cobrança no primeiro mês (fora das Metas)',
  mensais_com_duas_cobrancas: 'Mensais com mais de uma cobrança no primeiro mês (só a primeira conta)',
  dia_fora_do_extrato: 'Emissões com data fora do mês do extrato',
  provisorios_antigos: 'Meses anteriores ao mês passado com comissão ainda provisória no portal',
} satisfies Record<keyof Pendencias, string>;

const SUSPENSA = {
  despublicada: 'a posição foi despublicada',
  titular_trocado: 'o titular da coleta mudou',
  coleta_desligada: 'a coleta foi desligada',
} satisfies Record<NonNullable<Coleta['suspensa_por']>, string>;

const quando = (iso: string) => new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
const listaPulados = (meses: Publicacao['competencias_puladas']) =>
  meses.map((c) => `${c.competencia.slice(0, 7)} (${MOTIVO[c.motivo]})`).join(', ');
const listaMeses = (meses: string[]) => meses.map((m) => m.slice(0, 7)).join(', ');

function fimDoMes(mes: string): string {
  const [ano = 0, m = 0] = mes.split('-').map(Number);
  return new Date(Date.UTC(ano, m, 0)).toISOString().slice(0, 10);
}

/** O que vale nas Metas: cada competência guarda a posição com que foi publicada. */
export function JustosOficial({ consulta }: { consulta: Consulta }) {
  const comissao = consulta.comissao_visivel;
  const parciais = consulta.oficial.filter((o) => o.aberta && o.corte < fimDoMes(o.mes.month));
  return <section className="surface-card" aria-label="Posição oficial Justos">
    <h2>Justos · Posição oficial nas Metas</h2>
    {consulta.oficial.length === 0 ? <p>Nenhuma competência publicada para este titular.</p>
      : <div className="table-wrap"><table className="data-table">
        <caption>Competências Justos publicadas nas Metas</caption>
        <thead><tr><th>Mês</th><th>Situação</th><th>Corte</th><th>Prêmio por emissão</th><th>Ajustes</th><th>Realizado nas Metas</th>{comissao && <th>Comissão do painel</th>}</tr></thead>
        <tbody>{consulta.oficial.map((o) => <tr key={o.mes.month}>
          <th scope="row">{o.mes.month.slice(0, 7)}</th><td>{o.aberta ? 'Aberta' : 'Fechada'}</td><td>{o.corte}</td>
          <td>{reais(o.mes.premium_cents)}</td><td>{reais(o.mes.adjustment_cents)}</td>
          <td>{reais(o.mes.premium_cents + o.mes.adjustment_cents)}</td>
          {comissao && <td>{o.mes.commission_panel_cents === null ? 'Não informada' : reais(o.mes.commission_panel_cents)}{o.mes.commission_provisional ? ' · provisória' : ''}</td>}
        </tr>)}</tbody>
      </table></div>}
    {parciais.map((o) => <p key={o.mes.month} role="status">
      {o.mes.month.slice(0, 7)} está publicado só até {o.corte}. Se nenhuma posição nova for publicada até o dia 1 do mês seguinte, o mês fecha com esse corte.
    </p>)}
  </section>;
}

export function JustosResumo({ posicao, comissaoVisivel }: { posicao: Posicao; comissaoVisivel: boolean }) {
  const publicada = posicao.competencias_publicadas.length > 0 && posicao.competencias_pendentes.length === 0;
  const emParte = posicao.competencias_publicadas.length > 0 && !publicada;
  const p = posicao.pacote;
  const [ano, setAno] = useState(p.end.slice(0, 4));
  const anos = [...new Set(p.months.map((m) => m.month.slice(0, 4)))].sort();
  const meses = p.months.filter((m) => m.month.startsWith(ano));
  const total = (key: 'premium_cents' | 'adjustment_cents' | 'movement_cents') =>
    meses.reduce((s, m) => s + m[key], 0);
  const comissao = meses.some((m) => m.commission_panel_cents === null)
    ? null : meses.reduce((s, m) => s + (m.commission_panel_cents ?? 0), 0);
  const provisoria = meses.some((m) => m.commission_provisional);
  return <section className="surface-card" aria-label="Resultado Justos">
    <h2>Justos · {publicada ? 'Publicada nas Metas' : emParte ? 'Publicada em parte' : 'Em conferência'}</h2>
    <p>Corte: {p.start} a {p.end}. {posicao.origem === 'portal' ? 'Prêmio cheio na emissão, lido do portal da Justos.' : 'Prêmio líquido integral dos PDFs por emissão.'}</p>
    {emParte && <p role="status">Meses publicados nas Metas: {listaMeses(posicao.competencias_publicadas)}. Faltam: {listaMeses(posicao.competencias_pendentes)}. Só os valores dos meses que faltam estão em conferência, separados do realizado oficial das Metas.</p>}
    {!publicada && !emParte && <p role="status">Valores conhecidos em conferência, separados do realizado oficial das Metas.</p>}
    {posicao.competencias_fora.length > 0 && <p>Meses fechados que esta posição não altera: {listaMeses(posicao.competencias_fora)}. O realizado, a comissão e os desafios deles ficam como estão nas Metas.</p>}
    <label>Ano <select aria-label="Ano Justos" value={ano} onChange={(e) => setAno(e.target.value)}>
      {anos.map((a) => <option key={a}>{a}</option>)}
    </select></label>
    <dl className="mp-metricas">
      <div><dt>Prêmio por emissão no ano</dt><dd>{reais(total('premium_cents'))}</dd></div>
      <div><dt>Ajustes comprovados no ano</dt><dd>{reais(total('adjustment_cents'))}</dd></div>
      <div><dt>Consolidado de emissão no ano</dt><dd>{reais(total('premium_cents') + total('adjustment_cents'))}</dd></div>
      <div><dt>Movimentação financeira no ano</dt><dd>{reais(total('movement_cents'))}</dd></div>
      {comissaoVisivel && <div><dt>Comissão do painel{provisoria ? ' (provisória)' : ''}</dt><dd>{comissao === null ? 'Não informada' : reais(comissao)}</dd></div>}
    </dl>
    <p>{comissaoVisivel ? 'Movimentação e comissão são indicadores separados' : 'A movimentação é um indicador separado'} do prêmio integral por emissão.</p>
    {posicao.origem === 'arquivo' && <p>Pendências documentais: {p.blockers.documents}. Movimentos sem vínculo: {p.blockers.unlinked_movements}.
      {' '}Ausências na fonte: {p.blockers.source_absences}. Erros técnicos: {p.blockers.technical_errors}.</p>}
    <div className="table-wrap"><table className="data-table">
      <caption>Produção Justos mensal em {ano}</caption>
      <thead><tr><th>Mês</th><th>Prêmio por emissão</th><th>Ajustes</th><th>Movimentação</th>{comissaoVisivel && <th>Comissão do painel</th>}</tr></thead>
      <tbody>{meses.map((m) => <tr key={m.month}>
        <th scope="row">{m.month.slice(0, 7)}</th><td>{reais(m.premium_cents)}</td>
        <td>{reais(m.adjustment_cents)}</td><td>{reais(m.movement_cents)}</td>
        {comissaoVisivel && <td>{m.commission_panel_cents === null ? 'Não informada' : reais(m.commission_panel_cents)}{m.commission_provisional ? ' · provisória' : ''}</td>}
      </tr>)}</tbody>
    </table></div>
    {comissaoVisivel && meses.some((m) => m.commission_csv_cents === null) && <p>Detalhamento de comissão não informado em uma ou mais competências; o agregado do painel tem origem própria.</p>}
  </section>;
}

/** Se a próxima coleta atualiza as Metas sozinha e, se não, por quê. */
function JustosAutomatica({ coleta }: { coleta: Coleta }) {
  if (coleta.publicar_automatico) return <>
    <p><strong>Atualização automática das Metas: ativa.</strong></p>
    {coleta.meses_pulados.length > 0 && <p>Meses que ficaram de fora na última publicação: {listaPulados(coleta.meses_pulados)}.</p>}
  </>;
  const motivo = !coleta.ligada ? 'a coleta está desligada. Ligue a coleta e publique uma posição do portal para ativar'
    : `${coleta.suspensa_por ? SUSPENSA[coleta.suspensa_por] : 'falta a sua primeira publicação'}. Publique a posição do portal do titular da coleta para ativar`;
  return <p><strong>Atualização automática das Metas: suspensa</strong>, porque {motivo}.</p>;
}

/** Titular e chave da coleta automática, com o resultado da última tentativa. Só para o editor. */
function JustosColeta({ coleta, titulares, ocupado, salvar }: {
  coleta: Coleta; titulares: Titular[]; ocupado: boolean; salvar: (titular: string, ligada: boolean) => void;
}) {
  const [titular, setTitular] = useState(coleta.titular_id ?? '');
  const [ligada, setLigada] = useState(coleta.ligada);
  const mudou = titular !== (coleta.titular_id ?? '') || ligada !== coleta.ligada;
  const pendencias = (Object.keys(PENDENCIA) as (keyof Pendencias)[])
    .filter((k) => (coleta.pendencias?.[k] ?? 0) > 0);
  return <section className="surface-card" aria-label="Coleta automática Justos">
    <h2>Coleta automática · {coleta.ligada ? 'Ligada' : 'Desligada'}</h2>
    <p>Lê o portal da Justos nos dias úteis e guarda uma posição. A primeira publicação nas Metas é sua; depois dela, cada coleta conferida atualiza sozinha os meses abertos já publicados e inclui o mês novo se o anterior estava publicado.</p>
    <JustosAutomatica coleta={coleta} />
    <form onSubmit={(e) => { e.preventDefault(); salvar(titular, ligada); }}>
      <label>Titular da coleta <select style={{ maxWidth: '100%' }} value={titular} onChange={(e) => setTitular(e.target.value)} disabled={ocupado} required>
        <option value="">Selecione o titular</option>
        {titulares.filter((t) => t.ativo || t.id === coleta.titular_id).map((t) => <option value={t.id} key={t.id}>{t.nome} · {t.codigo_comercial}{t.ativo ? '' : ' (inativo)'}</option>)}
      </select></label>
      <label><input type="checkbox" checked={ligada} onChange={(e) => setLigada(e.target.checked)} disabled={ocupado} /> Coletar automaticamente</label>
      <button className="btn btn-primary" disabled={ocupado || !titular || !mudou}>Salvar coleta</button>
    </form>
    <p>Última coleta: {coleta.ultima_coleta_em ? quando(coleta.ultima_coleta_em) : 'nenhuma ainda'}.</p>
    {coleta.falha && <p role="alert">{coleta.ultima_tentativa_em ? `Tentativa de ${quando(coleta.ultima_tentativa_em)}: ` : ''}{coleta.falha} A última posição foi mantida.</p>}
    {coleta.pendencias && (pendencias.length === 0 ? <p>Nenhuma pendência na última coleta.</p> : <>
      <p>Pendências da última coleta (não impedem publicar):</p>
      <ul>{pendencias.map((k) => <li key={k}>{PENDENCIA[k]}: {coleta.pendencias?.[k]}</li>)}</ul>
    </>)}
    {coleta.ligada && <p>Com a coleta ligada, o envio de arquivo fica desativado. Para enviar um arquivo, desligue a coleta.</p>}
  </section>;
}

/** O que impede publicar: lançamentos manuais Justos dos meses abertos, de todos os comerciais. */
function JustosManuais({ manuais, ocupado, excluir }: { manuais: Manual[]; ocupado: boolean; excluir: (m: Manual) => void }) {
  return <section className="surface-card" aria-label="Lançamentos manuais Justos">
    <h2>Lançamentos manuais nos meses abertos</h2>
    <p>Enquanto um mês tiver lançamento manual, de qualquer comercial, a publicação pula esse mês.</p>
    <div className="table-wrap"><table className="data-table">
      <caption>Lançamentos manuais Justos nos meses abertos</caption>
      <thead><tr><th>Titular</th><th>Data</th><th>Tipo</th><th>Valor</th><th>Ação</th></tr></thead>
      <tbody>{manuais.map((m) => <tr key={m.id}>
        <th scope="row">{m.titular}</th><td>{m.data}</td><td>{TIPO[m.tipo]}</td><td>{reais(m.valor_centavos)}</td>
        <td><button type="button" className="btn btn-secondary" disabled={ocupado} aria-label={`Excluir ${TIPO[m.tipo].toLowerCase()} de ${m.titular}, ${m.data}, ${reais(m.valor_centavos)}`} onClick={() => excluir(m)}>Excluir</button></td>
      </tr>)}</tbody>
    </table></div>
  </section>;
}

function erro(e: unknown): string {
  if (e instanceof ApiError && e.status === 413) return ACIMA_DO_LIMITE;
  return e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível concluir a operação Justos.';
}

async function consultar(owner: string, signal?: AbortSignal): Promise<Consulta> {
  const r = await apiFetch(`/justos/renda?usuario_id=${encodeURIComponent(owner)}`, { signal });
  return await r.json() as Consulta;
}

export function JustosPage() {
  useDocumentTitle('Produção · Justos');
  const { user } = useAuth();
  const [cfg, setCfg] = useState<Configuracao | null>(null);
  const [titulares, setTitulares] = useState<Titular[]>([]);
  const [manuais, setManuais] = useState<Manual[]>([]);
  const [erroManuais, setErroManuais] = useState('');
  const [coleta, setColeta] = useState<Coleta | null>(null);
  const [erroColeta, setErroColeta] = useState('');
  const [owner, setOwner] = useState('');
  const [consulta, setConsulta] = useState<Consulta | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [estado, setEstado] = useState('Selecione o titular para consultar a Justos.');
  const [erroLeitura, setErroLeitura] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const lerManuais = useCallback(async (signal?: AbortSignal) => {
    try {
      const r = await apiFetch('/justos/renda/manuais', { signal });
      setManuais(await r.json() as Manual[]);
      setErroManuais('');
    } catch {
      if (!signal?.aborted) setErroManuais('Não foi possível ler os lançamentos manuais. A lista pode estar incompleta ou desatualizada; recarregue a página.');
    }
  }, []);
  const lerColeta = useCallback(async (signal?: AbortSignal) => {
    try {
      const r = await apiFetch('/justos/coleta', { signal });
      setColeta(await r.json() as Coleta);
      setErroColeta('');
    } catch {
      if (!signal?.aborted) setErroColeta('Não foi possível ler a coleta automática. Recarregue a página.');
    }
  }, []);
  useEffect(() => {
    const c = new AbortController();
    lerConfiguracao(c.signal).then(async (r) => {
      setCfg(r);
      if (!r.editor) {
        if (user) setOwner(user.id);
        return;
      }
      void lerManuais(c.signal);
      void lerColeta(c.signal);
      const lista = await apiFetch('/justos/renda/titulares', { signal: c.signal });
      setTitulares(await lista.json() as Titular[]);
    }).catch((e: unknown) => { if (!c.signal.aborted) setEstado(erro(e)); });
    return () => c.abort();
  }, [user, lerManuais, lerColeta]);
  useEffect(() => {
    if (!owner) return;
    const c = new AbortController();
    consultar(owner, c.signal)
      .then((r) => { setConsulta(r); setEstado(r.vigente ? '' : 'Nenhuma posição Justos vigente para este titular.'); })
      .catch((e: unknown) => { if (!c.signal.aborted) { setConsulta(null); setEstado(erro(e)); } });
    return () => c.abort();
  }, [owner]);
  /** Roda a ação do editor, mostra a mensagem dela e relê a tela. O 404 e o 409 também releem:
   * algo mudou no servidor. */
  const executar = async (acao: () => Promise<string>) => {
    setOcupado(true);
    setErroLeitura('');
    let reler = true;
    try {
      setEstado(await acao());
    } catch (e) {
      setEstado(erro(e));
      reler = e instanceof ApiError && (e.status === 404 || e.status === 409);
    }
    try {
      if (reler) {
        await Promise.all([lerManuais(), lerColeta()]);
        if (owner) setConsulta(await consultar(owner));
      }
    } catch {
      setErroLeitura('Não foi possível reler a posição. Os dados abaixo podem estar desatualizados; recarregue a página.');
    } finally { setOcupado(false); }
  };
  const importar = async (e: FormEvent) => {
    e.preventDefault();
    if (!file || !owner) return;
    if (file.size > LIMITE) { setEstado(ACIMA_DO_LIMITE); return; }
    let pacote: unknown;
    try { pacote = JSON.parse(await file.text()); }
    catch { setEstado('O arquivo não é um JSON válido. Exporte de novo pelo bot.'); return; }
    await executar(async () => {
      const r = await apiFetch('/justos/renda', { method: 'POST', body: { usuario_id: owner, pacote } });
      return (await r.json() as Posicao).ativa ? 'Posição importada. Reimportar o mesmo arquivo não duplica valores.'
        : 'Este arquivo já foi importado e substituído. A posição atual foi preservada.';
    });
  };
  const salvarColeta = (titular: string, ligada: boolean) => void executar(async () => {
    await apiFetch('/justos/coleta', { method: 'PUT', body: { titular_id: titular, ligada } });
    return ligada ? 'Coleta automática ligada. A próxima leitura dos portais já inclui a Justos.' : 'Coleta automática desligada.';
  });
  const publicar = (id: string) => void executar(async () => {
    const p = await (await apiFetch(`/justos/renda/${id}/publicar`, { method: 'POST' })).json() as Publicacao;
    const puladas = listaPulados(p.competencias_puladas);
    return `Publicada nas Metas: ${listaMeses(p.competencias_publicadas)}.`
      + (puladas && ` Ficaram de fora: ${puladas}.`)
      + (p.competencias_fora.length > 0 ? ` Meses fechados que esta posição não altera: ${listaMeses(p.competencias_fora)}.` : '');
  });
  const despublicar = (id: string, meses: string) => {
    const suspende = coleta?.publicar_automatico && coleta.titular_id === owner
      ? ' A atualização automática fica suspensa até você publicar de novo.' : '';
    if (!window.confirm(`Despublicar a Justos de ${meses}? O realizado sai das Metas. ${SEM_VOLTA}${suspende}`)) return;
    void executar(async () => {
      await apiFetch(`/justos/renda/${id}/despublicar`, { method: 'POST' });
      return `Posição despublicada: ${meses}. Meses fechados não mudaram.`;
    });
  };
  const excluirManual = (m: Manual) => {
    const alvo = `${TIPO[m.tipo].toLowerCase()} manual Justos de ${m.titular} de ${m.data}, no valor de ${reais(m.valor_centavos)}`;
    const efeito = m.tipo === 'venda' ? 'O valor sai das Metas'
      : 'O total do mês volta ao corte anterior, se houver,';
    if (!window.confirm(`Excluir ${alvo}? ${efeito} e não dá para desfazer.`)) return;
    void executar(async () => {
      await apiFetch(`/justos/renda/manuais/${m.tipo}/${m.id}?data=${m.data}&valor_centavos=${m.valor_centavos}`, { method: 'DELETE' });
      return `Lançamento excluído: ${alvo}.`;
    });
  };
  const vigente = consulta?.vigente;
  const abertas = consulta?.oficial.filter((o) => o.aberta) ?? [];
  const publicadas = [...new Set(abertas.map((o) => o.importacao_id))].map((id) => ({
    id, meses: listaMeses(abertas.filter((o) => o.importacao_id === id).map((o) => o.mes.month)),
  }));
  const ativaAutomatica = vigente?.origem === 'portal' && !!coleta?.ligada && !coleta.publicar_automatico
    && coleta.titular_id === vigente.usuario_id
    && (vigente.competencias_pendentes.length > 0 || abertas.some((o) => o.importacao_id === vigente.id));
  const inativo = titulares.some((t) => t.id === owner && !t.ativo);
  return <AppShell sectionTitle="Produção" wide>
    <div className="page-header"><h1>Renda Justos</h1><p>Emissões e movimentação com posição mensal e anual.</p></div>
    <ProducaoSubnav />
    {cfg?.editor && <section className="surface-card">
      <label>Titular das Metas <select style={{ maxWidth: '100%' }} value={owner} onChange={(e) => { setConsulta(null); setErroLeitura(''); setOwner(e.target.value); }} disabled={ocupado}>
        <option value="">Selecione o titular</option>
        {titulares.map((t) => <option value={t.id} key={t.id}>{t.nome} · {t.codigo_comercial}{t.ativo ? '' : ' (inativo)'}</option>)}
      </select></label>
      {inativo && <p>Titular inativo nas Metas: dá para consultar e despublicar, não para importar nem publicar.</p>}
      {coleta && !coleta.ligada && <form onSubmit={(e) => { void importar(e); }}>
        <label>Arquivo agregado Justos (.json) <input type="file" accept=".json,application/json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} disabled={ocupado} /></label>
        <button className="btn btn-primary" disabled={ocupado || !owner || !file || inativo}>Importar posição</button>
      </form>}
    </section>}
    {erroColeta && <p role="alert">{erroColeta}</p>}
    {cfg?.editor && coleta && <JustosColeta key={`${coleta.titular_id}-${coleta.ligada}`} coleta={coleta} titulares={titulares} ocupado={ocupado} salvar={salvarColeta} />}
    {erroManuais && <p role="alert">{erroManuais}</p>}
    {cfg?.editor && manuais.length > 0 && <JustosManuais manuais={manuais} ocupado={ocupado} excluir={excluirManual} />}
    {estado && <p role="status">{estado}</p>}
    {erroLeitura && <p role="alert">{erroLeitura}</p>}
    {consulta && <JustosOficial consulta={consulta} />}
    {cfg?.editor && publicadas.length > 0 && <section className="surface-card">
      <p>Despublicar tira a Justos só dos meses indicados. Depois é possível publicar de novo ou passar o arquivo a outro titular. {SEM_VOLTA}</p>
      {publicadas.map(({ id, meses }) => <button key={id} type="button" className="btn btn-secondary" disabled={ocupado} onClick={() => despublicar(id, meses)}>Despublicar {meses}</button>)}
    </section>}
    {consulta && vigente && <JustosResumo key={vigente.id} posicao={vigente} comissaoVisivel={consulta.comissao_visivel} />}
    {cfg?.editor && vigente && (vigente.competencias_pendentes.length > 0 || ativaAutomatica) && <section className="surface-card">
      <p>{vigente.origem === 'arquivo' && 'Publicação exige posição homologada sem bloqueios documentais. '}Meses com lançamento manual Justos, de qualquer comercial, ou publicados para outro titular ficam de fora; os demais são publicados.{vigente.competencias_pendentes.length > 0 && ` Meses abertos pendentes: ${listaMeses(vigente.competencias_pendentes)}.`}</p>
      {ativaAutomatica && <p>Publicar esta posição ativa a atualização automática das próximas coletas.</p>}
      <button type="button" className="btn btn-primary" disabled={ocupado || inativo || vigente.pacote.state !== 'homologado'} onClick={() => publicar(vigente.id)}>Publicar nas Metas</button>
    </section>}
  </AppShell>;
}
