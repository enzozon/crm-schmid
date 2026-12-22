import { useEffect, useMemo, useState, type FormEvent } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { ApiError, apiFetch } from '../../api/client';
import { triggerDownload } from '../../api/producao';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { EChart } from '../../components/producao/EChart';
import { ProducaoErro, ProducaoSkeleton, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { buildAxisStyle, buildTooltipStyle, getChartPalette } from '../../components/producao/chartTheme';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { formatarData, formatarDataHora } from '../../utils/documentos';
import {
  formatarCompetencia, formatarEixoCurto, formatarInteiro, formatarMoeda, formatarMoeda2,
} from '../../utils/producaoFormat';

type Producao = components['schemas']['ProducaoYouse'];
type Mes = components['schemas']['MesProducaoYouse'];
type Coleta = components['schemas']['ColetaYouse'];
type Importacao = components['schemas']['ImportacaoYouse'];
type Indicador = Exclude<keyof components['schemas']['AnoProducaoYouse'], 'ano' | 'meses'>;
type Situacao = Coleta['meses'][number]['situacao'];

const LIMITE = 10 * 1024 * 1024;
const INDICADORES: { chave: Indicador; rotulo: string; dinheiro?: boolean; nota?: string }[] = [
  { chave: 'premio_emitido', rotulo: 'Prêmio emitido', dinheiro: true },
  { chave: 'premio_liquido', rotulo: 'Prêmio líquido', dinheiro: true },
  { chave: 'vendas_novas', rotulo: 'Vendas novas', dinheiro: true },
  { chave: 'cancelamento_valor', rotulo: 'Valor cancelado', dinheiro: true },
  { chave: 'vendas_realizadas', rotulo: 'Vendas realizadas' },
  { chave: 'renovacoes', rotulo: 'Renovações' },
  { chave: 'cancelamentos_qtd', rotulo: 'Cancelamentos' },
  { chave: 'cotacoes_realizadas', rotulo: 'Cotações realizadas' },
  { chave: 'apolices_ativas', rotulo: 'Apólices ativas', nota: 'No último mês' },
];
const SITUACAO: Record<Situacao, { rotulo: string; classe: string }> = {
  ativo: { rotulo: 'em uso', classe: 'badge-success' },
  previa: { rotulo: 'não conferiu', classe: 'badge-warn' },
  substituido: { rotulo: 'histórico', classe: 'badge-neutral' },
};
const RELATORIOS = ['vendas', 'cancelamentos'] as const;

const contar = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

function textoAviso(mes: Mes, aviso: string): string {
  const [codigo, relatorio, n] = aviso.split(':');
  const quando = formatarCompetencia(mes.competencia);
  return codigo === 'linhas_fora_do_card'
    ? `${quando}: o portal contou ${contar(Number(n), 'linha', 'linhas')} a menos que o relatório de ${relatorio}. Vale o número do portal.`
    : `${quando}: ${aviso}`;
}

function textoImportacao(r: Importacao): string {
  if (r.repetida) return 'Este pacote já tinha sido importado. Nada mudou.';
  const n = (s: Situacao) => r.meses.filter((m) => m.situacao === s).length;
  const partes = [contar(n('ativo'), 'mês publicado', 'meses publicados')];
  if (n('previa')) partes.push(contar(n('previa'), 'mês não conferiu', 'meses não conferiram'));
  if (n('substituido')) {
    partes.push(`${contar(n('substituido'), 'mês guardado', 'meses guardados')} só no histórico, porque já havia coleta mais nova`);
  }
  return `Pacote importado: ${partes.join('; ')}.`;
}

const textoErro = (e: unknown) =>
  e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível concluir a operação.';

async function ler(veCatalogo: boolean, signal?: AbortSignal): Promise<[Producao, Coleta[]]> {
  return Promise.all([
    apiFetch('/producao/youse', { signal }).then((r) => r.json() as Promise<Producao>),
    veCatalogo
      ? apiFetch('/producao/youse/coletas', { signal }).then((r) => r.json() as Promise<Coleta[]>)
      : [],
  ]);
}

function Grafico({ meses, ano }: { meses: Mes[]; ano: number }) {
  const p = getChartPalette();
  const series = [
    { chave: 'premio_emitido', nome: 'Prêmio emitido', cor: p.auto },
    { chave: 'premio_liquido', nome: 'Prêmio líquido', cor: p.demaisRe },
    { chave: 'cancelamento_valor', nome: 'Valor cancelado', cor: p.residencial },
  ] as const;
  const eixo = buildAxisStyle(p);
  const option: EChartsCoreOption = {
    grid: { left: 8, right: 8, top: 16, bottom: 8, containLabel: true },
    tooltip: { ...buildTooltipStyle(p), valueFormatter: (v: unknown) => formatarMoeda2(Number(v)) },
    xAxis: {
      type: 'category', ...eixo, splitLine: { show: false },
      data: meses.map((m) => `${formatarCompetencia(m.competencia)}${m.fechado ? '' : ' (parcial)'}`),
    },
    yAxis: { type: 'value', ...eixo, axisLabel: { ...eixo.axisLabel, formatter: formatarEixoCurto } },
    series: series.map((s) => ({
      type: 'bar', name: s.nome, barMaxWidth: 22, barGap: '12%',
      itemStyle: { color: s.cor, borderRadius: [4, 4, 0, 0] },
      data: meses.map((m) => m[s.chave]),
    })),
  };
  return (
    <section className="chart-card" aria-label="Gráfico mensal" style={{ marginBottom: '16px' }}>
      <div className="chart-card-head">
        <div>
          <h2 className="chart-card-title">Prêmio e cancelamento por mês</h2>
          <p className="chart-card-sub">Total da assessoria em {ano}, em reais</p>
        </div>
        <div className="chart-legend">
          {series.map((s) => (
            <span key={s.chave} className="chart-legend-item">
              <span className="chart-legend-swatch" style={{ background: s.cor }} aria-hidden="true" />
              {s.nome}
            </span>
          ))}
        </div>
      </div>
      <EChart option={option} height={300} className="chart-box"
        ariaLabel={`Prêmio emitido, prêmio líquido e valor cancelado por mês em ${ano}. Os valores estão na tabela abaixo.`} />
    </section>
  );
}

function TabelaMeses({ meses, ano, onBaixar }: {
  meses: Mes[]; ano: number; onBaixar?: (mes: Mes, tipo: (typeof RELATORIOS)[number]) => void;
}) {
  return (
    <section className="surface-card" style={{ marginBottom: '16px' }}>
      <div className="table-wrap">
        <table className="data-table">
          <caption>Produção Youse por mês em {ano}</caption>
          <thead>
            <tr>
              <th scope="col">Mês</th>
              {INDICADORES.map((i) => <th scope="col" key={i.chave}>{i.rotulo}</th>)}
              {onBaixar ? <th scope="col">Relatórios</th> : null}
            </tr>
          </thead>
          <tbody>
            {meses.map((m) => (
              <tr key={m.id}>
                <th scope="row">
                  {formatarCompetencia(m.competencia)}
                  {m.fechado ? null : <> <span className="badge badge-info">parcial até {formatarData(m.periodo_fim)}</span></>}
                </th>
                {INDICADORES.map((i) => (
                  <td key={i.chave}>{i.dinheiro ? formatarMoeda2(m[i.chave]) : formatarInteiro(m[i.chave])}</td>
                ))}
                {onBaixar ? (
                  <td>
                    <div className="row-actions" style={{ flexWrap: 'nowrap' }}>
                      {RELATORIOS.map((tipo) => (
                        <button key={tipo} type="button" className="btn btn-secondary btn-sm"
                          aria-label={`Baixar ${tipo} de ${formatarCompetencia(m.competencia)}`}
                          onClick={() => onBaixar(m, tipo)}>
                          {tipo === 'vendas' ? 'Vendas' : 'Cancelamentos'}
                        </button>
                      ))}
                    </div>
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Catalogo({ coletas }: { coletas: Coleta[] }) {
  return (
    <section className="surface-card" aria-labelledby="youse-coletas">
      <h2 id="youse-coletas">Coletas guardadas</h2>
      <p>Toda coleta importada fica guardada com os relatórios originais. Nada é apagado.</p>
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr><th scope="col">Coletada em</th><th scope="col">Importada em</th><th scope="col">Por</th><th scope="col">Meses</th></tr></thead>
          <tbody>
            {coletas.map((c) => (
              <tr key={c.id}>
                <th scope="row">{formatarDataHora(c.coletado_em)}</th>
                <td>{formatarDataHora(c.importado_em)}</td>
                <td>{c.importado_por}</td>
                <td>
                  <div className="row-actions">
                    {c.meses.map((m) => (
                      <span key={m.id} className={`badge ${SITUACAO[m.situacao].classe}`}>
                        {formatarCompetencia(m.competencia)} · {SITUACAO[m.situacao].rotulo}
                      </span>
                    ))}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function YousePage() {
  useDocumentTitle('Produção · Youse');
  const { user } = useAuth();
  const papel = user?.papel;
  const gestor = papel === 'gestor';
  const veCatalogo = gestor || papel === 'administrativo';
  const [dados, setDados] = useState<Producao | null>(null);
  const [coletas, setColetas] = useState<Coleta[]>([]);
  const [anoEscolhido, setAnoEscolhido] = useState<number | null>(null);
  const [erroLeitura, setErroLeitura] = useState('');
  const [erroAcao, setErroAcao] = useState('');
  const [aviso, setAviso] = useState('');
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [ocupado, setOcupado] = useState(false);

  const mostrar = ([producao, catalogo]: [Producao, Coleta[]]) => {
    setDados(producao);
    setColetas(catalogo);
    setErroLeitura('');
  };
  const carregar = () => ler(veCatalogo).then(mostrar).catch((e: unknown) => setErroLeitura(textoErro(e)));

  useEffect(() => {
    if (!papel) return;
    const c = new AbortController();
    ler(veCatalogo, c.signal)
      .then((r) => { if (!c.signal.aborted) mostrar(r); })
      .catch((e: unknown) => { if (!c.signal.aborted) setErroLeitura(textoErro(e)); });
    return () => c.abort();
  }, [papel, veCatalogo]);

  const importar = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const formulario = e.currentTarget;
    if (!arquivo) return;
    setAviso('');
    setErroAcao('');
    if (arquivo.size > LIMITE) { setErroAcao('O arquivo passa do limite de 10 MB. Nada foi importado.'); return; }
    setOcupado(true);
    try {
      const corpo = new FormData();
      corpo.append('arquivo', arquivo);
      const r = await apiFetch('/producao/youse/coletas', { method: 'POST', body: corpo });
      setAviso(textoImportacao(await r.json() as Importacao));
      setArquivo(null);
      formulario.reset();
      await carregar();
    } catch (falha) {
      setErroAcao(textoErro(falha));
    } finally {
      setOcupado(false);
    }
  };

  const baixar = async (mes: Mes, tipo: (typeof RELATORIOS)[number]) => {
    setErroAcao('');
    try {
      const r = await apiFetch(`/producao/youse/meses/${mes.id}/${tipo}.csv`);
      triggerDownload(await r.blob(), `youse-${mes.competencia.slice(0, 7)}-${tipo}.csv`, r.headers.get('Content-Disposition'));
    } catch (falha) {
      setErroAcao(textoErro(falha));
    }
  };

  const ano = dados?.anos.find((a) => a.ano === anoEscolhido) ?? dados?.anos[0];
  const meses = useMemo(
    () => dados?.meses.filter((m) => m.competencia.startsWith(`${ano?.ano}-`)) ?? [], [dados, ano],
  );
  const avisos = meses.flatMap((m) => m.avisos.map((a) => textoAviso(m, a)));

  return (
    <AppShell sectionTitle="Produção" wide>
      <div className="page-header">
        <h1>Produção Youse</h1>
        <p>Indicadores mensais da assessoria no portal da Youse.</p>
      </div>
      <ProducaoSubnav atualizadoAte={dados ? meses.at(-1)?.periodo_fim ?? null : undefined} />

      {gestor ? (
        <form className="surface-card" style={{ marginBottom: '16px' }} onSubmit={(e) => { void importar(e); }}>
          <label>Pacote da Youse (.zip){' '}
            <input type="file" accept=".zip,application/zip" disabled={ocupado}
              onChange={(e) => setArquivo(e.target.files?.[0] ?? null)} />
          </label>
          <button className="btn btn-primary" style={{ width: 'fit-content' }} disabled={ocupado || !arquivo}>
            {ocupado ? 'Importando…' : 'Importar pacote'}
          </button>
        </form>
      ) : null}
      {aviso ? <div className="alert alert-success" role="status" style={{ marginBottom: '16px' }}>{aviso}</div> : null}
      {erroAcao ? <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>{erroAcao}</div> : null}
      {erroLeitura ? <ProducaoErro mensagem={erroLeitura} onRetry={() => void carregar()} /> : null}
      {!dados && !erroLeitura ? <ProducaoSkeleton label="Carregando a produção Youse…" /> : null}

      {dados?.previas.map((p) => (
        <div key={p.id} className="alert alert-warn" role="status" style={{ marginBottom: '16px' }}>
          <span>
            {formatarCompetencia(p.competencia)} não conferiu na coleta de {formatarDataHora(p.coletado_em)} e não foi
            publicado. Regras: {p.regras_falhas.join(', ')}.
          </span>
        </div>
      ))}
      {dados && !ano ? (
        <ProducaoVazio titulo="Nenhum mês importado"
          descricao={gestor ? 'Importe o pacote gerado pelo coletor da Youse.' : 'Os números aparecem depois da primeira importação.'} />
      ) : null}

      {dados && ano ? (
        <>
          <p>
            <label>Ano{' '}
              <select value={ano.ano} onChange={(e) => setAnoEscolhido(Number(e.target.value))}>
                {dados.anos.map((a) => <option key={a.ano}>{a.ano}</option>)}
              </select>
            </label>{' '}
            {contar(ano.meses, 'mês importado', 'meses importados')}
            {dados.coletado_em ? ` · última coleta em ${formatarDataHora(dados.coletado_em)}` : ''}
          </p>
          <section className="kpi-grid" aria-label={`Indicadores de ${ano.ano}`}>
            {INDICADORES.map((i) => (
              <article key={i.chave} className="kpi-card">
                <div className="kpi-label"><span>{i.rotulo}</span></div>
                <div className="kpi-value">{i.dinheiro ? formatarMoeda(ano[i.chave]) : formatarInteiro(ano[i.chave])}</div>
                <div className="kpi-sub">{i.nota ?? 'Soma dos meses importados'}</div>
              </article>
            ))}
          </section>
          <Grafico meses={meses} ano={ano.ano} />
          <TabelaMeses meses={meses} ano={ano.ano} onBaixar={gestor ? (m, t) => void baixar(m, t) : undefined} />
          {avisos.length > 0 ? (
            <section className="surface-card" aria-label="Observações" style={{ marginBottom: '16px' }}>
              <h2>Observações</h2>
              <ul>{avisos.map((a) => <li key={a}>{a}</li>)}</ul>
            </section>
          ) : null}
        </>
      ) : null}
      {veCatalogo && coletas.length > 0 ? <Catalogo coletas={coletas} /> : null}
    </AppShell>
  );
}
