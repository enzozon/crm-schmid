import type { FiltrosJustos, NaoVinculadasJustos, RankingJustos, ValoresApolicesJustos } from '../../../api/justos';
import { IconBarChart, IconTrendingUp, IconWarning } from '../../Icons';
import { reais } from '../../../pages/metas/api';
import { Link } from '../../../router';
import { formatarCnpj } from '../../../utils/documentos';
import { formatarInteiro, formatarPctPontos, STATUS_COMPARATIVO_LABEL } from '../../../utils/producaoFormat';
import { NomeCorretora } from '../NomeCorretora';
import { ProducaoVazio } from '../ProducaoStates';
import { mesAno } from './contas';
import { CAMINHO_CORRETORAS_JUSTOS } from './referencia';
import { listaMeses } from './textos';

const SELO = {
  cresceu: 'badge badge-success',
  caiu: 'badge badge-error',
  nova: 'badge badge-warn',
  parou: 'badge badge-neutral',
  indisponivel: 'badge badge-neutral',
};

/** Título e ícone de cada regra de insight (spec 054); a frase é a da API. */
const INSIGHT: Record<string, { titulo: string; icone: typeof IconBarChart; alerta?: boolean }> = {
  a: { titulo: 'Maior alta e maior queda', icone: IconTrendingUp },
  b: { titulo: 'Pararam de produzir', icone: IconWarning, alerta: true },
  c: { titulo: 'Peso das maiores', icone: IconBarChart },
  d: { titulo: 'Sem produção no ano', icone: IconWarning, alerta: true },
  e: { titulo: 'Mês sem detalhe', icone: IconWarning, alerta: true },
  f: { titulo: 'Cancelam mais que a média', icone: IconWarning, alerta: true },
  g: { titulo: 'Cancelamento subiu', icone: IconTrendingUp, alerta: true },
};

/** Negrito em valores e percentuais, sem mudar o texto. */
const realcar = (texto: string) => texto.split(/(R\$\s?[\d.]+,\d{2}|\d+(?:,\d+)?%)/)
  .map((parte, i) => (i % 2 ? <strong key={i}>{parte}</strong> : parte));

const normalizar = (texto: string) => texto.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

export const NOTA_APOLICES = 'Emitida, cancelada e líquida vêm das apólices. Em mês fechado o prêmio emitido não muda mais e pode diferir da emitida. O cancelamento entra no mês em que aparece. Apólice a conferir ainda não conta como cancelada.';

export function CabecalhoApolices() {
  return (
    <>
      <th scope="col" className="num-col">Emitida</th>
      <th scope="col" className="num-col">Cancelada</th>
      <th scope="col" className="num-col">Líquida</th>
      <th scope="col" className="num-col">% cancelado</th>
    </>
  );
}

export function CelulasApolices({ valores }: { valores?: ValoresApolicesJustos | null }) {
  const pct = valores?.cancelado_bp;
  return (
    <>
      <td role="cell" className="num-col just-extra" data-rotulo={valores ? 'Emitida' : undefined}>{valores && reais(valores.emitida_centavos)}</td>
      <td role="cell" className="num-col just-extra" data-rotulo={valores ? 'Cancelada' : undefined}>{valores && reais(valores.cancelada_centavos)}</td>
      <td role="cell" className="num-col just-extra" data-rotulo={valores ? 'Líquida' : undefined}>
        {valores && <strong>{reais(valores.liquida_centavos)}</strong>}
      </td>
      <td role="cell" className="num-col just-extra" data-rotulo={pct != null ? '% cancelado' : undefined}>
        {pct != null && formatarPctPontos(pct / 100)}
      </td>
    </>
  );
}

export function JustosRanking({ dados, filtros, busca, comercial }: {
  dados: RankingJustos;
  filtros: FiltrosJustos;
  busca: string;
  comercial: boolean;
}) {
  const faltantes = dados.competencias_sem_detalhe;
  const faltantesSerie = dados.sem_producao_meses_faltantes ?? [];
  const incompleto = filtros.periodo === 'ano' && faltantes.length > 0;
  const mesFaltando = filtros.periodo === 'mes' && faltantes.length > 0;
  const comparar = !incompleto && !mesFaltando && (filtros.periodo === 'ano' || dados.fechado !== false);
  const termo = normalizar(busca.trim());
  const itens = dados.itens.filter((item) => normalizar(item.nome).includes(termo));
  const comissao = !comercial && dados.comissao_visivel && itens.some((item) => item.comissao_centavos != null);
  const participacao = !comercial && itens.some((item) => item.participacao_bp != null);
  const situacao = comparar && itens.some((item) => item.situacao != null);
  const total = comercial ? null : dados.apolices_total;
  const semCorretora = dados.apolices_sem_corretora;
  // A busca é por nome: com ela, as linhas que fecham a soma não fazem sentido.
  const somas = total && !termo ? [
    ...(semCorretora && (semCorretora.emitida_centavos || semCorretora.cancelada_centavos)
      ? [{ nome: 'Sem corretora', valores: semCorretora }] : []),
    { nome: 'Total das apólices', valores: total },
  ] : [];
  const temSoma = somas.some(({ valores }) => valores.emitida_centavos || valores.cancelada_centavos);
  const insights = incompleto ? [] : (dados.insights ?? []).filter(
    (insight) => !comercial || insight.regra === 'a' || insight.regra === 'e',
  );
  const extras = [participacao, situacao, comissao].filter(Boolean).length;
  const query = new URLSearchParams(filtros);
  const ficha = (id: string) => `${CAMINHO_CORRETORAS_JUSTOS}/${encodeURIComponent(id)}?${query}`;

  return (
    <>
      {faltantes.length > 0 && (
        <p className="alert alert-warn" role="status">
          {incompleto ? `ano incompleto: faltam ${listaMeses(faltantes)}` : `${listaMeses(faltantes)} faltando`}
        </p>
      )}
      {!comercial && !mesFaltando && (dados.total_centavos != null || dados.total_quantidade != null) && (
        <p className="just-total">
          <strong>Total do período</strong>
          {dados.total_centavos != null && reais(dados.total_centavos)}
          {dados.total_centavos != null && dados.total_quantidade != null && ' · '}
          {dados.total_quantidade != null && `${formatarInteiro(dados.total_quantidade)} apólices`}
        </p>
      )}
      {situacao && filtros.periodo === 'ano' && dados.mes_atual && (
        <p className="chart-note">
          Situação do último mês fechado ({mesAno(dados.mes_atual)}
          {dados.mes_base && <> × {mesAno(dados.mes_base)}</>}).
        </p>
      )}
      {total && <p className="chart-note">{NOTA_APOLICES}</p>}
      {insights.length > 0 && (
        <section aria-labelledby="justos-ranking-insights">
          <h3 id="justos-ranking-insights" className="surface-card-title">Insights</h3>
          <ul className="just-insights">
            {insights.map(({ regra, texto }) => {
              const tipo = INSIGHT[regra] ?? { titulo: 'Destaque', icone: IconBarChart };
              return (
                <li key={regra} className={tipo.alerta ? 'just-insight alerta' : 'just-insight'}>
                  <h4><span aria-hidden="true">{tipo.icone}</span>{tipo.titulo}</h4>
                  <p>{realcar(texto)}</p>
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {itens.length === 0 && !temSoma ? (
        <ProducaoVazio
          titulo={dados.itens.length > 0 ? 'Nenhuma corretora encontrada' : 'Nenhuma corretora no ranking'}
          descricao={dados.itens.length > 0 ? 'Ajuste o nome na busca.'
            : mesFaltando ? 'O detalhamento da competência selecionada está faltando.'
            : 'Não há registros de corretoras para o período selecionado.'}
        />
      ) : (
        <div className="table-wrap">
          <div className="table-scroll">
            <table role="table" className="data-table just-ranking">
              <caption className="sr-only">Ranking de corretoras da Justos</caption>
              <thead role="rowgroup">
                <tr role="row">
                  <th scope="col">Posição</th>
                  <th scope="col">Corretora</th>
                  <th scope="col" className="num-col">Prêmio emitido</th>
                  <th scope="col" className="num-col">Quantidade</th>
                  {total && <CabecalhoApolices />}
                  {participacao && <th scope="col" className="num-col">Participação</th>}
                  {situacao && <th scope="col">Situação</th>}
                  {comissao && <th scope="col" className="num-col">Comissão</th>}
                </tr>
              </thead>
              <tbody role="rowgroup">
                {itens.map((item) => (
                  <tr role="row" key={item.corretor_id}>
                    <td role="cell" className="just-pos">
                      {item.posicao}º{comercial && ' na sua carteira'}
                    </td>
                    <td role="cell" className="just-nome">
                      <Link to={ficha(item.corretor_id)} style={{ overflowWrap: 'anywhere' }}>
                        <NomeCorretora nome={item.nome} />
                      </Link>
                    </td>
                    <td role="cell" className="num-col just-premio" data-rotulo={item.premio_centavos != null && !mesFaltando ? 'Prêmio emitido' : undefined}>
                      {item.premio_centavos != null && !mesFaltando && reais(item.premio_centavos)}
                    </td>
                    <td role="cell" className="num-col just-extra" data-rotulo={item.quantidade != null && !mesFaltando ? 'Quantidade' : undefined}>
                      {item.quantidade != null && !mesFaltando && formatarInteiro(item.quantidade)}
                    </td>
                    {total && <CelulasApolices valores={item.apolices} />}
                    {participacao && (
                      <td role="cell" className="just-part" data-rotulo={item.participacao_bp != null ? 'Participação' : undefined}>
                        {item.participacao_bp != null && (
                          <span className="just-part-valor">
                            <span className="just-barra" aria-hidden="true">
                              <span style={{ width: `${Math.min(item.participacao_bp / 100, 100)}%` }} />
                            </span>
                            {formatarPctPontos(item.participacao_bp / 100)}
                          </span>
                        )}
                      </td>
                    )}
                    {situacao && (
                      <td role="cell" className="just-sit" data-rotulo={item.situacao ? 'Situação' : undefined}>
                        {item.situacao && (
                          <span className={SELO[item.situacao]}>
                            {item.situacao === 'cresceu' && <span aria-hidden="true">▲ </span>}
                            {item.situacao === 'caiu' && <span aria-hidden="true">▼ </span>}
                            {STATUS_COMPARATIVO_LABEL[item.situacao]}
                            {item.variacao_bp != null && <> · {formatarPctPontos(item.variacao_bp / 100)}</>}
                          </span>
                        )}
                      </td>
                    )}
                    {comissao && (
                      <td role="cell" className="num-col just-extra" data-rotulo={item.comissao_centavos != null ? 'Comissão' : undefined}>
                        {item.comissao_centavos != null && reais(item.comissao_centavos)}
                      </td>
                    )}
                  </tr>
                ))}
                {somas.map(({ nome, valores }) => (
                  <tr role="row" className="just-soma" key={nome}>
                    <td role="cell" colSpan={4} className="just-nome">{nome}</td>
                    <CelulasApolices valores={valores} />
                    {extras > 0 && <td role="cell" className="just-vazia" colSpan={extras} />}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {dados.sem_producao != null && (
        <section className="surface-card" aria-labelledby="justos-sem-producao">
          <h3 id="justos-sem-producao" className="surface-card-title">Corretoras sem produção desde janeiro de 2026</h3>
          {dados.sem_producao.length > 0 ? (
            <>
              {faltantesSerie.length > 0 && <p className="chart-note">Nos meses com detalhe (faltam {listaMeses(faltantesSerie)}).</p>}
              <ul className="just-chips">
                {dados.sem_producao.map((item) => (
                  <li key={item.corretor_id}>
                    <Link to={ficha(item.corretor_id)} style={{ overflowWrap: 'anywhere' }}>
                      <NomeCorretora nome={item.nome} />
                    </Link>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="chart-note">Nenhuma corretora identificada nos meses com detalhe.</p>
          )}
        </section>
      )}
    </>
  );
}

export function JustosNaoVinculadas({ dados }: { dados: NaoVinculadasJustos }) {
  const comissao = dados.comissao_visivel && dados.itens.some((item) => item.comissao_centavos != null);
  return (
    <section className="surface-card" aria-labelledby="justos-nao-vinculadas">
      <h3 id="justos-nao-vinculadas" className="surface-card-title">Não vinculadas</h3>
      {dados.itens.length === 0 ? (
        <p className="chart-note">
          {dados.competencias_sem_detalhe.length > 0
            ? `Nenhum registro nos meses com detalhe (${listaMeses(dados.competencias_sem_detalhe)} faltando).`
            : 'Nenhum registro no período.'}
        </p>
      ) : (
        <div className="table-wrap">
          <div className="table-scroll">
            <table role="table" className="data-table tabela-bloco-movel" style={{ minWidth: 0 }}>
              <caption className="sr-only">Produção Justos não vinculada</caption>
              <thead role="rowgroup">
                <tr role="row">
                  <th scope="col">CNPJ</th>
                  <th scope="col" className="num-col">Prêmio emitido</th>
                  <th scope="col" className="num-col">Quantidade</th>
                  {comissao && <th scope="col" className="num-col">Comissão</th>}
                </tr>
              </thead>
              <tbody role="rowgroup">
                {dados.itens.map((item) => (
                  <tr role="row" key={item.documento ?? 'pf'}>
                    <td role="cell" data-rotulo={item.documento ? 'CNPJ' : undefined}>
                      {item.documento ? formatarCnpj(item.documento) : 'pessoa física'}
                    </td>
                    <td role="cell" className="num-col" data-rotulo={item.premio_centavos != null ? 'Prêmio emitido' : undefined}>
                      {item.premio_centavos != null && reais(item.premio_centavos)}
                    </td>
                    <td role="cell" className="num-col" data-rotulo={item.quantidade != null ? 'Quantidade' : undefined}>
                      {item.quantidade != null && formatarInteiro(item.quantidade)}
                    </td>
                    {comissao && (
                      <td role="cell" className="num-col" data-rotulo={item.comissao_centavos != null ? 'Comissão' : undefined}>
                        {item.comissao_centavos != null && reais(item.comissao_centavos)}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
