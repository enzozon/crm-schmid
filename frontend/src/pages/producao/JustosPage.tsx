import { useEffect, useState, type FormEvent } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { lerConfiguracao, reais, type Configuracao } from '../metas/api';

type Posicao = components['schemas']['PosicaoJustos'];

export function JustosResumo({ posicao }: { posicao: Posicao }) {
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
    <h2>Justos · {posicao.publicada ? 'Publicada nas Metas' : 'Em conferência'}</h2>
    <p>Corte: {p.start} a {p.end}. Prêmio líquido integral dos PDFs por emissão.</p>
    {!posicao.publicada && <p role="status">Valores conhecidos em conferência, separados do realizado oficial das Metas.</p>}
    <label>Ano <select aria-label="Ano Justos" value={ano} onChange={(e) => setAno(e.target.value)}>
      {anos.map((a) => <option key={a}>{a}</option>)}
    </select></label>
    <dl className="mp-metricas">
      <div><dt>Prêmio por emissão no ano</dt><dd>{reais(total('premium_cents'))}</dd></div>
      <div><dt>Ajustes comprovados no ano</dt><dd>{reais(total('adjustment_cents'))}</dd></div>
      <div><dt>Consolidado de emissão no ano</dt><dd>{reais(total('premium_cents') + total('adjustment_cents'))}</dd></div>
      <div><dt>Movimentação financeira no ano</dt><dd>{reais(total('movement_cents'))}</dd></div>
      <div><dt>Comissão do painel{provisoria ? ' (provisória)' : ''}</dt><dd>{comissao === null ? 'Não informada' : reais(comissao)}</dd></div>
    </dl>
    <p>Movimentação e comissão são indicadores separados do prêmio integral por emissão.</p>
    <p>Pendências documentais: {p.blockers.documents}. Movimentos sem vínculo: {p.blockers.unlinked_movements}.
      {' '}Ausências na fonte: {p.blockers.source_absences}. Erros técnicos: {p.blockers.technical_errors}.</p>
    <div className="table-wrap"><table className="data-table">
      <caption>Produção Justos mensal em {ano}</caption>
      <thead><tr><th>Mês</th><th>Prêmio por emissão</th><th>Ajustes</th><th>Movimentação</th><th>Comissão do painel</th></tr></thead>
      <tbody>{meses.map((m) => <tr key={m.month}>
        <th scope="row">{m.month.slice(0, 7)}</th><td>{reais(m.premium_cents)}</td>
        <td>{reais(m.adjustment_cents)}</td><td>{reais(m.movement_cents)}</td>
        <td>{m.commission_panel_cents === null ? 'Não informada' : reais(m.commission_panel_cents)}{m.commission_provisional ? ' · provisória' : ''}</td>
      </tr>)}</tbody>
    </table></div>
    {meses.some((m) => m.commission_csv_cents === null) && <p>Detalhamento de comissão não informado em uma ou mais competências; o agregado do painel tem origem própria.</p>}
  </section>;
}

function erro(e: unknown): string {
  return e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível concluir a operação Justos.';
}

export function JustosPage() {
  useDocumentTitle('Produção · Justos');
  const { user } = useAuth();
  const [cfg, setCfg] = useState<Configuracao | null>(null);
  const [owner, setOwner] = useState('');
  const [posicao, setPosicao] = useState<Posicao | null>(null);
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
    apiFetch(`/justos/renda?usuario_id=${encodeURIComponent(owner)}`, { signal: c.signal })
      .then((r) => r.json() as Promise<Posicao | null>)
      .then((r) => { setPosicao(r); setEstado(r ? '' : 'Nenhuma posição Justos importada para este titular.'); })
      .catch((e: unknown) => { if (!c.signal.aborted) { setPosicao(null); setEstado(erro(e)); } });
    return () => c.abort();
  }, [owner]);
  const importar = async (e: FormEvent) => {
    e.preventDefault();
    if (!file || !owner) return;
    setOcupado(true);
    try {
      if (file.size > 2 * 1024 * 1024) throw new Error('limite');
      const pacote: unknown = JSON.parse(await file.text());
      const r = await apiFetch('/justos/renda', { method: 'POST', body: { usuario_id: owner, pacote } });
      const p = await r.json() as Posicao;
      if (!p.ativa) { setEstado('Este arquivo já foi importado e substituído. A posição atual foi preservada.'); }
      else { setPosicao(p); setEstado('Posição importada. Reimportar o mesmo arquivo não duplica valores.'); }
    } catch (e) { setEstado(erro(e)); }
    finally { setOcupado(false); }
  };
  const publicar = async () => {
    if (!posicao) return;
    setOcupado(true);
    try {
      const r = await apiFetch(`/justos/renda/${posicao.id}/publicar`, { method: 'POST' });
      setPosicao(await r.json() as Posicao); setEstado('Posição homologada publicada nas Metas.');
    } catch (e) { setEstado(erro(e)); }
    finally { setOcupado(false); }
  };
  return <AppShell sectionTitle="Produção" wide>
    <div className="page-header"><h1>Renda Justos</h1><p>Emissões, movimentação e comissão com posição mensal e anual.</p></div>
    <ProducaoSubnav />
    {cfg?.editor && <section className="surface-card">
      <label>Titular das Metas <select value={owner} onChange={(e) => { setPosicao(null); setOwner(e.target.value); }} disabled={ocupado}>
        <option value="">Selecione o titular</option>
        {cfg.pessoas.filter((p) => p.comercial_ativo).map((p) => <option value={p.id} key={p.id}>{p.nome} · {p.codigo_comercial}</option>)}
      </select></label>
      <form onSubmit={(e) => { void importar(e); }}>
        <label>Arquivo agregado Justos (.json) <input type="file" accept=".json,application/json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} disabled={ocupado} /></label>
        <button className="btn btn-primary" disabled={ocupado || !owner || !file}>Importar posição</button>
      </form>
    </section>}
    {estado && <p role="status">{estado}</p>}
    {posicao && <JustosResumo key={posicao.id} posicao={posicao} />}
    {cfg?.editor && posicao && !posicao.publicada && <section className="surface-card">
      <p>Publicação exige posição homologada sem bloqueios documentais e sem lançamentos manuais conflitantes.</p>
      <button type="button" className="btn btn-primary" disabled={ocupado || posicao.pacote.state !== 'homologado'} onClick={() => { void publicar(); }}>Publicar nas Metas</button>
    </section>}
  </AppShell>;
}
