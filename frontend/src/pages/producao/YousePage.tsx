import { useEffect, useMemo, useState, type FormEvent } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { ApiError, apiFetch } from '../../api/client';
import { triggerDownload } from '../../api/producao';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { EChart } from '../../components/producao/EChart';
import { ProducaoAcessoRestrito, ProducaoErro, ProducaoSkeleton, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { buildAxisStyle, buildTooltipStyle, getChartPalette } from '../../components/producao/chartTheme';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { formatarData, formatarDataHora } from '../../utils/documentos';
import {
  formatarCompetencia, formatarEixoCurto, formatarInteiro, formatarMoeda, formatarMoeda2, podeVerYouse,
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
const REGRA_ARQUIVO = 'mes_ja_veio_do_arquivo';
const soArquivo = (regras: string[]) => regras.length === 1 && regras[0] === REGRA_ARQUIVO;
const outrasRegras = (regras: string[]) => regras.filter((r) => r !== REGRA_ARQUIVO);

const SITUACAO: Record<Situacao, { rotulo: string; classe: string }> = {
  ativo: { rotulo: 'em uso', classe: 'badge-success' },
  previa: { rotulo: 'não conferiu', classe: 'badge-warn' },
  substituido: { rotulo: 'histórico', classe: 'badge-neutral' },
};

function situacaoDoMes(m: Coleta['meses'][number]): { rotulo: string; classe: string } {
  if (m.situacao === 'previa' && soArquivo(m.regras_falhas)) {
    return { rotulo: 'só guardada', classe: 'badge-neutral' };
  }
  return SITUACAO[m.situacao];
}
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
  const nNaoConferiu = r.meses.filter(
    (m) => m.situacao === 'previa' && !soArquivo(m.regras_falhas),
  ).length;
  const nSoArquivo = r.meses.filter(
    (m) => m.situacao === 'previa' && soArquivo(m.regras_falhas),
  ).length;
  const partes = [contar(n('ativo'), 'mês publicado', 'meses publicados')];
  if (nNaoConferiu) partes.push(contar(nNaoConferiu, 'mês não conferiu', 'meses não conferiram'));
  if (nSoArquivo) {
    partes.push(
      contar(
        nSoArquivo,
        'mês já veio do arquivo da Youse e ficou só guardado',
        'meses já vieram do arquivo da Youse e ficaram só guardados',
      ),
    );
  }
  if (n('substituido')) {
    partes.push(`${contar(n('substituido'), 'mês guardado', 'meses guardados')} só no histórico, porque o mês em uso é mais novo ou mais completo`);
  }
  return `Pacote importado: ${partes.join('; ')}.`;
}

const textoErro = (e: unknown) =>
  e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível concluir a operação.';

async function ler(signal?: AbortSignal): Promise<[Producao, Coleta[]]> {
  return Promise.all([
    apiFetch('/producao/youse', { signal }).then((r) => r.json() as Promise<Producao>),
    apiFetch('/producao/youse/coletas', { signal }).then((r) => r.json() as Promise<Coleta[]>),
  ]);
}

function QuadroArquivo({ meses }: { meses: Mes[] }) {
  const vendas = meses.reduce((soma, m) => soma + m.premio_liquido, 0);
  const cancelamentos = meses.reduce((soma, m) => soma + (m.cancelamento_liquido ?? 0), 0);
  const saldo = vendas - cancelamentos;
  const primeiro = meses[0]!;
  const ultimo = meses.at(-1)!;
  const faixa = primeiro.competencia === ultimo.competencia
    ? formatarCompetencia(primeiro.competencia)
    : `${formatarCompetencia(primeiro.competencia)} a ${formatarCompetencia(ultimo.competencia)}`;

  return (
    <section className="surface-card youse-arquivo-card" aria-labelledby="youse-arquivo-titulo">
      <div>
        <h2 id="youse-arquivo-titulo" className="surface-card-title">
          Meses do arquivo da Youse (sem IOF)
        </h2>
        <p className="surface-card-desc">
          Vendas líquidas, cancelamentos líquidos e saldo de {faixa}. Total da assessoria, sem separação por corretora.
        </p>
      </div>
      <div className="summary-strip youse-arquivo-strip">
        <div className="summary-card">
          <span className="summary-label">Vendas líquidas</span>
          <strong className="summary-value youse-num">{formatarMoeda2(vendas)}</strong>
        </div>
        <div className="summary-card">
          <span className="summary-label">Cancelamentos líquidos</span>
          <strong className="summary-value youse-num">{formatarMoeda2(cancelamentos)}</strong>
        </div>
        <div className="summary-card">
          <span className="summary-label">Saldo sem IOF</span>
          <strong className="summary-value youse-num">{formatarMoeda2(saldo)}</strong>
        </div>
      </div>
      <div className="table-wrap table-scroll">
        <table className="data-table youse-arquivo-tabela">
          <caption className="sr-only">Vendas, cancelamentos e saldo sem IOF dos meses do arquivo</caption>
          <thead>
            <tr>
              <th scope="col">Mês</th>
              <th scope="col" className="num-col">Vendas líquidas</th>
              <th scope="col" className="num-col">Cancelamentos líquidos</th>
              <th scope="col" className="num-col">Saldo sem IOF</th>
            </tr>
          </thead>
          <tbody>
            {meses.map((m) => {
              const canc = m.cancelamento_liquido ?? 0;
              return (
                <tr key={m.id}>
                  <th scope="row">{formatarCompetencia(m.competencia)}</th>
                  <td className="num-col" data-label="Vendas líquidas">{formatarMoeda2(m.premio_liquido)}</td>
                  <td className="num-col" data-label="Cancelamentos líquidos">{formatarMoeda2(canc)}</td>
                  <td className="num-col youse-saldo" data-label="Saldo sem IOF">
                    {formatarMoeda2(m.premio_liquido - canc)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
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
          <p className="chart-card-sub">Total da assessoria em {ano}, em reais (sem separação por corretora)</p>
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
  meses: Mes[]; ano: number; onBaixar: (mes: Mes, tipo: (typeof RELATORIOS)[number]) => void;
}) {
  return (
    <section className="surface-card" style={{ marginBottom: '16px' }}>
      <div className="youse-tabela-head">
        <h2 className="surface-card-title">Produção Youse por mês em {ano}</h2>
        <p className="surface-card-desc">Meses vindos do arquivo não trazem apólices ativas, cotações nem CSVs.</p>
      </div>
      <div className="table-wrap table-scroll">
        <table className="data-table youse-tabela">
          <caption className="sr-only">Produção Youse por mês em {ano}</caption>
          <thead>
            <tr>
              <th scope="col">Mês</th>
              {INDICADORES.map((i) => <th scope="col" key={i.chave} className="num-col">{i.rotulo}</th>)}
              <th scope="col">Relatórios</th>
            </tr>
          </thead>
          <tbody>
            {meses.map((m) => (
              <tr key={m.id}>
                <th scope="row">
                  <div className="youse-mes-cell">
                    <span>{formatarCompetencia(m.competencia)}</span>
                    {m.origem === 'arquivo' ? (
                      <span className="badge badge-neutral">arquivo da Youse</span>
                    ) : m.fechado ? null : (
                      <span className="badge badge-info">parcial até {formatarData(m.periodo_fim)}</span>
                    )}
                  </div>
                </th>
                {INDICADORES.map((i) => (
                  <td key={i.chave} className="num-col">
                    {i.dinheiro ? formatarMoeda2(m[i.chave]) : formatarInteiro(m[i.chave])}
                  </td>
                ))}
                <td>
                  {m.origem === 'arquivo' ? (
                    <span className="youse-sem-relatorio" aria-label="Sem relatório para baixar">—</span>
                  ) : (
                    <div className="row-actions" style={{ flexWrap: 'nowrap' }}>
                      {RELATORIOS.map((tipo) => (
                        <button key={tipo} type="button" className="btn btn-secondary btn-sm"
                          aria-label={`Baixar ${tipo} de ${formatarCompetencia(m.competencia)}`}
                          onClick={() => onBaixar(m, tipo)}>
                          {tipo === 'vendas' ? 'Vendas' : 'Cancelamentos'}
                        </button>
                      ))}
                    </div>
                  )}
                </td>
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
      <h2 id="youse-coletas" className="surface-card-title">Coletas guardadas</h2>
      <p className="surface-card-desc">
        Os números ficam guardados sem prazo. Os relatórios originais, por pelo menos 5 anos a partir da coleta.
      </p>
      <div className="table-wrap table-scroll">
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
                    {c.meses.map((m) => {
                      const badge = situacaoDoMes(m);
                      return (
                        <span key={m.id} className={`badge ${badge.classe}`}>
                          {formatarCompetencia(m.competencia)} · {badge.rotulo}
                        </span>
                      );
                    })}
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
  const gestor = podeVerYouse(user?.papel);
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
  const carregar = () => ler().then(mostrar).catch((e: unknown) => setErroLeitura(textoErro(e)));

  useEffect(() => {
    if (!gestor) return;
    const c = new AbortController();
    ler(c.signal)
      .then((r) => { if (!c.signal.aborted) mostrar(r); })
      .catch((e: unknown) => { if (!c.signal.aborted) setErroLeitura(textoErro(e)); });
    return () => c.abort();
  }, [gestor]);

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
  const mesesArquivo = useMemo(() => meses.filter((m) => m.origem === 'arquivo'), [meses]);
  const mesesComCotacoes = useMemo(
    () => meses.filter((m) => m.cotacoes_realizadas !== null).length,
    [meses],
  );
  const avisos = meses.flatMap((m) => m.avisos.map((a) => textoAviso(m, a)));

  const notaIndicador = (i: (typeof INDICADORES)[number]): string => {
    if (i.chave === 'cotacoes_realizadas') {
      if (mesesComCotacoes === 0) return 'Não informado no arquivo';
      if (mesesComCotacoes < meses.length) return 'Soma só dos meses com cotações';
      return 'Soma dos meses importados';
    }
    if (i.chave === 'apolices_ativas') {
      return ano?.apolices_ativas === null ? 'Não informado no arquivo' : 'No último mês';
    }
    return i.nota ?? 'Soma dos meses importados';
  };

  if (user && !gestor) {
    return (
      <AppShell sectionTitle="Produção">
        <ProducaoSubnav />
        <ProducaoAcessoRestrito mensagem="Esta área está disponível apenas para o perfil gestor." />
      </AppShell>
    );
  }

  return (
    <AppShell sectionTitle="Produção" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Produção Youse</h1>
          <p className="page-desc">
            Indicadores mensais da assessoria na Youse. Os valores não separam por corretora.
          </p>
        </div>
      </div>
      <ProducaoSubnav atualizadoAte={dados ? meses.at(-1)?.periodo_fim ?? null : undefined} />

      <form className="surface-card youse-importar" onSubmit={(e) => { void importar(e); }}>
        <label className="youse-importar-campo">
          <span>Pacote da Youse (.zip)</span>
          <input type="file" accept=".zip,application/zip" disabled={ocupado}
            onChange={(e) => setArquivo(e.target.files?.[0] ?? null)} />
        </label>
        <button className="btn btn-primary" disabled={ocupado || !arquivo}>
          {ocupado ? 'Importando…' : 'Importar pacote'}
        </button>
      </form>
      {aviso ? <div className="alert alert-success" role="status" style={{ marginBottom: '16px' }}>{aviso}</div> : null}
      {erroAcao ? <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>{erroAcao}</div> : null}
      {erroLeitura ? <ProducaoErro mensagem={erroLeitura} onRetry={() => void carregar()} /> : null}
      {!dados && !erroLeitura ? <ProducaoSkeleton label="Carregando a produção Youse…" /> : null}

      {dados?.previas.map((p) => (
        soArquivo(p.regras_falhas) ? (
          <div key={p.id} className="alert youse-previa-arquivo" role="status" style={{ marginBottom: '16px' }}>
            <span>
              {formatarCompetencia(p.competencia)} já veio do arquivo da Youse; a coleta do portal ficou só guardada
              (coleta de {formatarDataHora(p.coletado_em)}).
            </span>
          </div>
        ) : (
          <div key={p.id} className="alert alert-warn" role="status" style={{ marginBottom: '16px' }}>
            <span>
              {formatarCompetencia(p.competencia)} não conferiu na coleta de {formatarDataHora(p.coletado_em)} e não foi
              publicado. Regras: {outrasRegras(p.regras_falhas).join(', ')}.
            </span>
          </div>
        )
      ))}
      {dados && !ano ? (
        <ProducaoVazio titulo="Nenhum mês importado"
          descricao="Importe o pacote gerado pelo coletor da Youse." />
      ) : null}

      {dados && ano ? (
        <>
          <div className="youse-barra">
            <label className="youse-ano">
              <span>Ano</span>
              <select className="input" value={ano.ano} onChange={(e) => setAnoEscolhido(Number(e.target.value))}>
                {dados.anos.map((a) => <option key={a.ano}>{a.ano}</option>)}
              </select>
            </label>
            <span className="youse-barra-meta">
              {contar(ano.meses, 'mês importado', 'meses importados')}
              {dados.coletado_em ? ` · última coleta em ${formatarDataHora(dados.coletado_em)}` : ''}
            </span>
          </div>
          <section className="kpi-grid" aria-label={`Indicadores de ${ano.ano}`}>
            {INDICADORES.map((i, idx) => (
              <article key={i.chave} className={idx === 0 ? 'kpi-card kpi-hero' : 'kpi-card'}>
                <div className="kpi-label"><span>{i.rotulo}</span></div>
                <div className="kpi-value">{i.dinheiro ? formatarMoeda(ano[i.chave]) : formatarInteiro(ano[i.chave])}</div>
                <div className="kpi-sub">{notaIndicador(i)}</div>
              </article>
            ))}
          </section>
          {mesesArquivo.length > 0 ? <QuadroArquivo meses={mesesArquivo} /> : null}
          <Grafico meses={meses} ano={ano.ano} />
          <TabelaMeses meses={meses} ano={ano.ano} onBaixar={(m, t) => void baixar(m, t)} />
          {avisos.length > 0 ? (
            <section className="surface-card" aria-label="Observações" style={{ marginBottom: '16px' }}>
              <h2 className="surface-card-title">Observações</h2>
              <ul>{avisos.map((a) => <li key={a}>{a}</li>)}</ul>
            </section>
          ) : null}
        </>
      ) : null}
      {coletas.length > 0 ? <Catalogo coletas={coletas} /> : null}
    </AppShell>
  );
}
