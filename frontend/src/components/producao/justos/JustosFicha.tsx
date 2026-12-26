import type { ReactNode } from 'react';
import type { MesCorretoraJustos, RankingJustos } from '../../../api/justos';
import { formatarInteiro, formatarPctPontos } from '../../../utils/producaoFormat';
import { apolicesDe, dinheiro, mesAno, mesMenos, percentual } from './contas';
import { FORMULA_CONVERSAO } from './cotacoes';
import { queVenderam } from './listas';
import { ProducaoErro } from '../ProducaoStates';
import type { Consulta } from './useConsulta';
import { AvisoCotacoes, SemDado, ValorConversao, ValorCotacoes, type CotacoesDoMes } from './ValoresCotacoes';

function Fato({ nome, valor, nota }: { nome: string; valor: ReactNode; nota?: ReactNode }) {
  return (
    <div>
      <span>{nome}</span>
      <strong>{valor}</strong>
      {nota && <small>{nota}</small>}
    </div>
  );
}

function Posicao({ ranking, corretorId, competencia, comercial }: {
  ranking: Consulta<RankingJustos>; corretorId: string; competencia: string; comercial: boolean;
}) {
  const nome = `Posição em ${mesAno(competencia)}`;
  const { dados, falha } = ranking;
  if (!dados) return <Fato nome={nome} valor={falha ? <SemDado /> : '…'} />;
  if (dados.competencias_sem_detalhe.length > 0) return <Fato nome={nome} valor={<SemDado />} />;
  const vendem = queVenderam(dados);
  const item = vendem.find((i) => i.corretor_id === corretorId);
  return item
    ? <Fato nome={nome} valor={`${item.posicao}º de ${vendem.length}`} nota={comercial ? 'na sua carteira' : 'com produção no mês'} />
    : <Fato nome={nome} valor="Fora do ranking" nota="sem produção no mês" />;
}

/** Último mês fechado contra o anterior, como nas listas de "Para quem ligar". */
function Variacao({ meses }: { meses: MesCorretoraJustos[] }) {
  const atual = meses.filter((m) => m.fechado).at(-1);
  const base = atual && meses.find((m) => m.competencia === mesMenos(atual.competencia, 1));
  if (!atual || !base) return <Fato nome="Variação" valor={<SemDado />} nota="faltam dois meses fechados" />;
  const nome = `Variação de ${mesAno(atual.competencia)} sobre ${mesAno(base.competencia)}`;
  if (atual.premio_centavos === null || base.premio_centavos === null) return <Fato nome={nome} valor={<SemDado />} />;
  const nota = `${dinheiro(base.premio_centavos)} para ${dinheiro(atual.premio_centavos)}`;
  const pct = percentual(atual.premio_centavos - base.premio_centavos, base.premio_centavos);
  if (pct === null) return <Fato nome={nome} valor={<SemDado texto="sem base" />} nota={nota} />;
  if (pct === 0) return <Fato nome={nome} valor="0,0%" nota={nota} />;
  return (
    <Fato nome={nome} nota={nota} valor={(
      <span className={pct < 0 ? 'just-queda' : 'just-alta'}>
        <span aria-hidden="true">{pct < 0 ? '▼ ' : '▲ '}</span>
        <span className="sr-only">{pct < 0 ? 'queda de ' : 'alta de '}</span>
        {formatarPctPontos(Math.abs(pct))}
      </span>
    )} />
  );
}

export function JustosFichaFatos({ meses, ranking, cotacoes, corretorId, competencia, comercial }: {
  meses: MesCorretoraJustos[];
  ranking: Consulta<RankingJustos>;
  cotacoes: CotacoesDoMes;
  corretorId: string;
  competencia: string;
  comercial: boolean;
}) {
  const mes = meses.find((m) => m.competencia === competencia);
  const apolices = comercial ? null : mes?.apolices;
  const lidas = mes ? apolicesDe(mes) : null;
  const linha = cotacoes.consulta.dados?.itens.find((i) => i.corretor_id === corretorId);
  const aberto = mes && !mes.fechado ? ' (mês aberto)' : '';
  return (
    <>
      {ranking.falha && (
        <ProducaoErro mensagem="Não foi possível carregar a posição no ranking." onRetry={ranking.repetir} />
      )}
      <div className="just-fatos">
        <Posicao ranking={ranking} corretorId={corretorId} competencia={competencia} comercial={comercial} />
        <Variacao meses={meses} />
        {apolices ? (
          <Fato nome={`Líquida em ${mesAno(competencia)}`}
            valor={lidas ? dinheiro(lidas.liquida_centavos) : <SemDado />}
            nota={lidas && `emitida ${dinheiro(lidas.emitida_centavos)}, cancelada ${dinheiro(lidas.cancelada_centavos)}${aberto}`} />
        ) : (
          <Fato nome={`Prêmio emitido em ${mesAno(competencia)}`}
            valor={mes?.premio_centavos == null ? <SemDado /> : dinheiro(mes.premio_centavos)} nota={aberto.trim()} />
        )}
        <Fato nome={`Conversão em ${mesAno(competencia)}`} valor={<ValorConversao mes={cotacoes} corretorId={corretorId} />}
          nota={linha?.conversao_bp != null
            ? `${formatarInteiro(linha.emitidas)} apólices ÷ ${formatarInteiro(linha.cotacoes)} cotações`
            : cotacoes.mesCorrente && cotacoes.consulta.dados && 'sai quando o mês fecha'} />
      </div>
    </>
  );
}

/** A rota dá um mês por consulta: aqui aparece só o da tela. */
export function JustosFichaCotacoes({ mes, corretorId, competencia }: {
  mes: CotacoesDoMes; corretorId: string; competencia: string;
}) {
  const linha = mes.consulta.dados?.itens.find((i) => i.corretor_id === corretorId);
  const carregando = !mes.consulta.dados && !mes.consulta.falha;
  return (
    <section className="chart-card" aria-labelledby="ficha-cotacoes">
      <h3 id="ficha-cotacoes" className="chart-card-title">Cotações em {mesAno(competencia)}</h3>
      <div className="just-fatos">
        <Fato nome="Cotações" valor={<ValorCotacoes mes={mes} corretorId={corretorId} />} />
        <Fato nome="Apólices emitidas" valor={carregando ? '…' : linha?.emitidas == null ? <SemDado /> : formatarInteiro(linha.emitidas)} />
        <Fato nome="Conversão" valor={<ValorConversao mes={mes} corretorId={corretorId} />} />
      </div>
      <AvisoCotacoes mes={mes} corretorId={corretorId} />
      <p className="chart-note">{FORMULA_CONVERSAO} Para ver outro mês, troque a competência no alto da ficha.</p>
    </section>
  );
}
