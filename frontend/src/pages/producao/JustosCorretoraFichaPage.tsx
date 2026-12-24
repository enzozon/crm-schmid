import { useEffect, useState } from 'react';
import { ApiError } from '../../api/client';
import { lerMesesCorretoraJustos, type MesCorretoraJustos } from '../../api/justos';
import { getFichaCorretoraProducao, type FichaCorretoraProducao } from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { EChart } from '../../components/producao/EChart';
import { NomeCorretora } from '../../components/producao/NomeCorretora';
import { ProducaoErro, ProducaoSkeleton, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { buildAxisStyle, buildTooltipStyle, getChartPalette } from '../../components/producao/chartTheme';
import { JustosCorretorasLayout } from '../../components/producao/justos/JustosCorretorasLayout';
import { CabecalhoApolices, CelulasApolices, NOTA_APOLICES } from '../../components/producao/justos/JustosRanking';
import { mesAno } from '../../components/producao/justos/contas';
import {
  CAMINHO_CORRETORAS_JUSTOS, competenciasJustos, filtrosJustos, PREMIO_EMITIDO,
} from '../../components/producao/justos/referencia';
import { listaMeses } from '../../components/producao/justos/textos';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarData } from '../../utils/documentos';
import { formatarEixoCurto, formatarInteiro, formatarMoeda2 } from '../../utils/producaoFormat';
import { reais } from '../metas/api';

function EvolucaoJustos({ meses, comercial }: { meses: MesCorretoraJustos[]; comercial: boolean }) {
  const [palette, setPalette] = useState(getChartPalette);
  useEffect(() => {
    const observer = new MutationObserver(() => setPalette(getChartPalette()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);
  const axis = buildAxisStyle(palette);
  const faltantes = meses.filter((mes) => mes.situacao_mes === 'sem_detalhe').map((mes) => mes.competencia);
  const comissao = !comercial && meses.some((mes) => mes.comissao_centavos != null);

  const apolices = !comercial && meses.some((mes) => mes.apolices != null);
  const ultimo = meses[meses.length - 1];

  if (meses.length === 0) return <p className="chart-note">Nenhuma competência disponível.</p>;

  return (
    <>
      <EChart
        height={260}
        ariaLabel="Evolução mensal do prêmio emitido da Justos"
        option={{
          grid: { left: 8, right: 8, top: 20, bottom: 8, containLabel: true },
          tooltip: {
            ...buildTooltipStyle(palette, 'axis'),
            valueFormatter: (valor: unknown) => typeof valor === 'number' ? reais(valor) : 'faltando',
          },
          xAxis: { ...axis, type: 'category', data: meses.map((mes) => mesAno(mes.competencia)) },
          yAxis: {
            ...axis,
            type: 'value',
            axisLabel: { ...axis.axisLabel, formatter: (valor: number) => formatarEixoCurto(valor / 100) },
          },
          series: [{
            name: 'Prêmio emitido',
            type: 'line',
            itemStyle: { color: palette.auto },
            data: meses.map((mes) => mes.situacao_mes === 'sem_detalhe' ? null : mes.premio_centavos ?? null),
          }],
        }}
      />
      {faltantes.length > 0 && <p className="chart-note">Meses com detalhe faltando no gráfico: {listaMeses(faltantes)}.</p>}
      {apolices && <p className="chart-note">{NOTA_APOLICES}</p>}
      <div className="table-wrap">
        <div className="table-scroll">
          <table role="table" className="data-table tabela-bloco-movel" style={{ minWidth: 0 }}>
            <caption className="sr-only">Detalhe mensal da Justos</caption>
            <thead role="rowgroup">
              <tr role="row">
                <th scope="col">Competência</th>
                <th scope="col">Situação do mês</th>
                <th scope="col" className="num-col">Prêmio emitido</th>
                <th scope="col" className="num-col">Quantidade</th>
                {apolices && <CabecalhoApolices />}
                {comissao && <th scope="col" className="num-col">Comissão</th>}
              </tr>
            </thead>
            <tbody role="rowgroup">
              {meses.map((mes) => (
                <tr role="row" key={mes.competencia}>
                  <td role="cell" data-rotulo="Competência">{mesAno(mes.competencia)}</td>
                  <td role="cell" data-rotulo="Situação do mês">
                    {mes.situacao_mes === 'sem_detalhe' ? 'faltando' : mes.fechado ? 'Fechado' : 'Aberto'}
                  </td>
                  <td role="cell" className="num-col" data-rotulo={mes.premio_centavos != null ? 'Prêmio emitido' : undefined}>
                    {mes.premio_centavos != null && reais(mes.premio_centavos)}
                  </td>
                  <td role="cell" className="num-col" data-rotulo={mes.quantidade != null ? 'Quantidade' : undefined}>
                    {mes.quantidade != null && formatarInteiro(mes.quantidade)}
                  </td>
                  {apolices && <CelulasApolices valores={mes.apolices} />}
                  {comissao && (
                    <td role="cell" className="num-col" data-rotulo={mes.comissao_centavos != null ? 'Comissão' : undefined}>
                      {mes.comissao_centavos != null && reais(mes.comissao_centavos)}
                    </td>
                  )}
                </tr>
              ))}
              {apolices && ultimo && (
                <tr role="row">
                  <td role="cell" colSpan={4} data-rotulo="Competência">Ano até {mesAno(ultimo.competencia)}</td>
                  <CelulasApolices valores={ultimo.apolices_ano} />
                  {comissao && <td role="cell" className="num-col" />}
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

function RealizadoBradesco({ ficha }: { ficha: FichaCorretoraProducao }) {
  const { realizado_mes, realizado_ano } = ficha.kpis;
  if (realizado_mes == null && realizado_ano == null) {
    return <p className="chart-note">Nenhum realizado disponível para esta corretora.</p>;
  }
  return (
    <>
      {ficha.referencia && <p className="chart-note">Referência Mapa/BI: {formatarData(ficha.referencia)}</p>}
      <div className="kpi-grid">
        {realizado_mes != null && <div className="kpi-card"><span className="kpi-label">Realizado no mês</span>
          <div className="kpi-value">{formatarMoeda2(realizado_mes)}</div></div>}
        {realizado_ano != null && <div className="kpi-card"><span className="kpi-label">Realizado no ano</span>
          <div className="kpi-value">{formatarMoeda2(realizado_ano)}</div></div>}
      </div>
    </>
  );
}

function Ficha({ corretorId, competencia, comercial }: {
  corretorId: string;
  competencia: string;
  comercial: boolean;
}) {
  const [meses, setMeses] = useState<MesCorretoraJustos[]>();
  const [bradesco, setBradesco] = useState<FichaCorretoraProducao>();
  const [erroJustos, setErroJustos] = useState<'ausente' | 'falha'>();
  const [erroBradesco, setErroBradesco] = useState<'ausente' | 'falha'>();
  const [tentativaJustos, setTentativaJustos] = useState(0);
  const [tentativaBradesco, setTentativaBradesco] = useState(0);
  const autorizado = meses !== undefined;

  useEffect(() => {
    const controle = new AbortController();
    lerMesesCorretoraJustos(corretorId, competencia, controle.signal)
      .then((dados) => { if (!controle.signal.aborted) setMeses(dados); })
      .catch((erro: unknown) => {
        if (!controle.signal.aborted) setErroJustos(erro instanceof ApiError && erro.status === 404 ? 'ausente' : 'falha');
      });
    return () => controle.abort();
  }, [corretorId, competencia, tentativaJustos]);

  useEffect(() => {
    if (!autorizado) return;
    const controle = new AbortController();
    getFichaCorretoraProducao(corretorId, {}, controle.signal)
      .then((dados) => { if (!controle.signal.aborted) setBradesco(dados); })
      .catch((erro: unknown) => {
        if (!controle.signal.aborted) setErroBradesco(erro instanceof ApiError && erro.status === 404 ? 'ausente' : 'falha');
      });
    return () => controle.abort();
  }, [autorizado, corretorId, tentativaBradesco]);

  if (erroJustos === 'ausente') return <ProducaoVazio titulo="Corretora não encontrada" descricao="A ficha não está disponível na sua carteira." />;
  if (erroJustos) return <ProducaoErro mensagem="Não foi possível carregar a ficha da Justos." onRetry={() => {
    setErroJustos(undefined);
    setTentativaJustos((atual) => atual + 1);
  }} />;
  if (!meses) return <ProducaoSkeleton label="Carregando ficha da corretora…" />;

  return (
    <>
      <h2 className="page-title" style={{ overflowWrap: 'anywhere' }}>
        {bradesco?.nome ? <NomeCorretora nome={bradesco.nome} /> : 'Ficha da corretora'}
      </h2>
      <section className="chart-card" aria-labelledby="ficha-justos">
        <h3 id="ficha-justos" className="chart-card-title">Justos — prêmio emitido</h3>
        <p className="chart-note">{PREMIO_EMITIDO}</p>
        <EvolucaoJustos meses={meses} comercial={comercial} />
      </section>
      <section className="chart-card" aria-labelledby="ficha-bradesco">
        <h3 id="ficha-bradesco" className="chart-card-title">Bradesco — realizado do grupo</h3>
        {bradesco ? <RealizadoBradesco ficha={bradesco} /> : erroBradesco === 'ausente' ? (
          <p className="chart-note">Nenhum realizado disponível para esta corretora.</p>
        ) : erroBradesco ? (
          <ProducaoErro mensagem="Não foi possível carregar o realizado do Bradesco." onRetry={() => {
            setErroBradesco(undefined);
            setTentativaBradesco((atual) => atual + 1);
          }} />
        ) : <p className="chart-note" role="status">Carregando realizado do Bradesco…</p>}
      </section>
    </>
  );
}

export function JustosCorretoraFichaPage({ corretorId }: { corretorId: string }) {
  useDocumentTitle('Produção · Justos · Ficha da corretora');
  const { location } = useRouter();
  const { user } = useAuth();
  const filtros = filtrosJustos(location.search, competenciasJustos());
  return (
    <JustosCorretorasLayout>
      <div className="detail-sections">
        <div>
          <Link to={`${CAMINHO_CORRETORAS_JUSTOS}?${new URLSearchParams(filtros)}`} className="btn btn-secondary btn-sm">
            ← Voltar para corretoras
          </Link>
        </div>
        <Ficha key={`${user?.id}:${user?.papel}:${corretorId}:${filtros.competencia}`} corretorId={corretorId}
          competencia={filtros.competencia} comercial={user?.papel === 'comercial'} />
      </div>
    </JustosCorretorasLayout>
  );
}
