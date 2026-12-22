import { useEffect, useState, type FormEvent } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { lerConfiguracao, reais, type Configuracao } from '../metas/api';

type Posicao = components['schemas']['PosicaoJustos'];
type Consulta = components['schemas']['ConsultaJustos'];

const listaMeses = (meses: string[]) => meses.map((m) => m.slice(0, 7)).join(', ');

/** O que vale nas Metas: cada competência guarda a posição com que foi publicada. */
export function JustosOficial({ consulta }: { consulta: Consulta }) {
  const comissao = consulta.comissao_visivel;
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
  </section>;
}

export function JustosResumo({ posicao, comissaoVisivel }: { posicao: Posicao; comissaoVisivel: boolean }) {
  const publicada = posicao.competencias_publicadas.length > 0 && posicao.competencias_pendentes.length === 0;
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
    <h2>Justos · {publicada ? 'Publicada nas Metas' : 'Em conferência'}</h2>
    <p>Corte: {p.start} a {p.end}. Prêmio líquido integral dos PDFs por emissão.</p>
    {!publicada && <p role="status">Valores conhecidos em conferência, separados do realizado oficial das Metas.</p>}
    {posicao.competencias_fora.length > 0 && <p>Meses fechados nas Metas, fora da publicação: {listaMeses(posicao.competencias_fora)}. O realizado, a comissão e os desafios desses meses não mudam.</p>}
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
    <p>Pendências documentais: {p.blockers.documents}. Movimentos sem vínculo: {p.blockers.unlinked_movements}.
      {' '}Ausências na fonte: {p.blockers.source_absences}. Erros técnicos: {p.blockers.technical_errors}.</p>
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

function erro(e: unknown): string {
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
  const [owner, setOwner] = useState('');
  const [consulta, setConsulta] = useState<Consulta | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [estado, setEstado] = useState('Selecione o titular para consultar a Justos.');
  const [ocupado, setOcupado] = useState(false);
  useEffect(() => {
    const c = new AbortController();
    lerConfiguracao(c.signal).then((r) => {
      setCfg(r);
      if (!r.editor && user) setOwner(user.id);
    }).catch((e: unknown) => { if (!c.signal.aborted) setEstado(erro(e)); });
    return () => c.abort();
  }, [user]);
  useEffect(() => {
    if (!owner) return;
    const c = new AbortController();
    consultar(owner, c.signal)
      .then((r) => { setConsulta(r); setEstado(r.vigente ? '' : 'Nenhuma posição Justos vigente para este titular.'); })
      .catch((e: unknown) => { if (!c.signal.aborted) { setConsulta(null); setEstado(erro(e)); } });
    return () => c.abort();
  }, [owner]);
  /** Roda a ação do editor e relê as duas posições; a mensagem sai da resposta da ação. */
  const executar = async (acao: () => Promise<Response>, mensagem: (p: Posicao) => string) => {
    setOcupado(true);
    try {
      const p = await (await acao()).json() as Posicao;
      setConsulta(await consultar(owner));
      setEstado(mensagem(p));
    } catch (e) { setEstado(erro(e)); }
    finally { setOcupado(false); }
  };
  const importar = (e: FormEvent) => {
    e.preventDefault();
    if (!file || !owner) return;
    void executar(async () => {
      if (file.size > 2 * 1024 * 1024) throw new Error('limite');
      const pacote: unknown = JSON.parse(await file.text());
      return apiFetch('/justos/renda', { method: 'POST', body: { usuario_id: owner, pacote } });
    }, (p) => p.ativa ? 'Posição importada. Reimportar o mesmo arquivo não duplica valores.'
      : 'Este arquivo já foi importado e substituído. A posição atual foi preservada.');
  };
  const publicar = (id: string) => void executar(
    () => apiFetch(`/justos/renda/${id}/publicar`, { method: 'POST' }),
    (p) => `Publicada nas Metas: ${listaMeses(p.competencias_publicadas)}.${p.competencias_fora.length > 0 ? ` Fora, por estarem fechados: ${listaMeses(p.competencias_fora)}.` : ''}`,
  );
  const despublicar = (id: string) => {
    if (!window.confirm('Despublicar a Justos? O realizado das competências abertas sai das Metas.')) return;
    void executar(
      () => apiFetch(`/justos/renda/${id}/despublicar`, { method: 'POST' }),
      () => 'Posição despublicada das competências abertas. Meses fechados não mudaram.',
    );
  };
  const vigente = consulta?.vigente;
  const publicadas = [...new Set(consulta?.oficial.filter((o) => o.aberta).map((o) => o.importacao_id))];
  return <AppShell sectionTitle="Produção" wide>
    <div className="page-header"><h1>Renda Justos</h1><p>Emissões e movimentação com posição mensal e anual.</p></div>
    <ProducaoSubnav />
    {cfg?.editor && <section className="surface-card">
      <label>Titular das Metas <select value={owner} onChange={(e) => { setConsulta(null); setOwner(e.target.value); }} disabled={ocupado}>
        <option value="">Selecione o titular</option>
        {cfg.pessoas.filter((p) => p.comercial_ativo).map((p) => <option value={p.id} key={p.id}>{p.nome} · {p.codigo_comercial}</option>)}
      </select></label>
      <form onSubmit={importar}>
        <label>Arquivo agregado Justos (.json) <input type="file" accept=".json,application/json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} disabled={ocupado} /></label>
        <button className="btn btn-primary" disabled={ocupado || !owner || !file}>Importar posição</button>
      </form>
    </section>}
    {estado && <p role="status">{estado}</p>}
    {consulta && <JustosOficial consulta={consulta} />}
    {cfg?.editor && publicadas.length > 0 && <section className="surface-card">
      <p>Despublicar tira a Justos só das competências abertas. Depois é possível publicar de novo ou passar o arquivo a outro titular.</p>
      {publicadas.map((id) => <button key={id} type="button" className="btn btn-secondary" disabled={ocupado} onClick={() => despublicar(id)}>Despublicar das Metas</button>)}
    </section>}
    {consulta && vigente && <JustosResumo key={vigente.id} posicao={vigente} comissaoVisivel={consulta.comissao_visivel} />}
    {cfg?.editor && vigente && vigente.competencias_pendentes.length > 0 && <section className="surface-card">
      <p>Publicação exige posição homologada sem bloqueios documentais e sem lançamentos manuais Justos no mês, de nenhum comercial. Vale só para: {listaMeses(vigente.competencias_pendentes)}.</p>
      <button type="button" className="btn btn-primary" disabled={ocupado || vigente.pacote.state !== 'homologado'} onClick={() => publicar(vigente.id)}>Publicar nas Metas</button>
    </section>}
  </AppShell>;
}
