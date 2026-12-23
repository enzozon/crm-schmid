import type { FiltrosJustos, NaoVinculadasJustos, RankingJustos } from '../../../api/justos';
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

const normalizar = (texto: string) => texto.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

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
  const insights = incompleto ? [] : (dados.insights ?? []).filter(
    (insight) => !comercial || insight.regra === 'a' || insight.regra === 'e',
  );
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
        <p className="surface-card-desc">
          <strong>Total do período</strong>
          {dados.total_centavos != null && <> · {reais(dados.total_centavos)}</>}
          {dados.total_quantidade != null && <> · {formatarInteiro(dados.total_quantidade)} apólices</>}
        </p>
      )}
      {situacao && filtros.periodo === 'ano' && dados.mes_atual && (
        <p className="chart-note">
          Situação do último mês fechado ({mesAno(dados.mes_atual)}
          {dados.mes_base && <> × {mesAno(dados.mes_base)}</>}).
        </p>
      )}
      {itens.length === 0 ? (
        <ProducaoVazio
          titulo={dados.itens.length > 0 ? 'Nenhuma corretora encontrada' : 'Nenhuma corretora no ranking'}
          descricao={dados.itens.length > 0 ? 'Ajuste o nome na busca.'
            : mesFaltando ? 'O detalhamento da competência selecionada está faltando.'
            : 'Não há registros de corretoras para o período selecionado.'}
        />
      ) : (
        <div className="table-wrap">
          <div className="table-scroll">
            <table role="table" className="data-table tabela-bloco-movel" style={{ minWidth: 0 }}>
              <caption className="sr-only">Ranking de corretoras da Justos</caption>
              <thead role="rowgroup">
                <tr role="row">
                  <th scope="col">Posição</th>
                  <th scope="col">Corretora</th>
                  <th scope="col" className="num-col">Prêmio emitido</th>
                  <th scope="col" className="num-col">Quantidade</th>
                  {participacao && <th scope="col" className="num-col">Participação</th>}
                  {situacao && <th scope="col">Situação</th>}
                  {comissao && <th scope="col" className="num-col">Comissão</th>}
                </tr>
              </thead>
              <tbody role="rowgroup">
                {itens.map((item) => (
                  <tr role="row" key={item.corretor_id}>
                    <td role="cell" data-rotulo="Posição">
                      {item.posicao}º{comercial && ' na sua carteira'}
                    </td>
                    <td role="cell" data-rotulo="Corretora" className="corretor-col">
                      <Link to={ficha(item.corretor_id)} style={{ overflowWrap: 'anywhere' }}>
                        <NomeCorretora nome={item.nome} />
                      </Link>
                    </td>
                    <td role="cell" className="num-col" data-rotulo={item.premio_centavos != null ? 'Prêmio emitido' : undefined}>
                      {item.premio_centavos != null && reais(item.premio_centavos)}
                    </td>
                    <td role="cell" className="num-col" data-rotulo={item.quantidade != null ? 'Quantidade' : undefined}>
                      {item.quantidade != null && formatarInteiro(item.quantidade)}
                    </td>
                    {participacao && (
                      <td role="cell" className="num-col" data-rotulo={item.participacao_bp != null ? 'Participação' : undefined}>
                        {item.participacao_bp != null && formatarPctPontos(item.participacao_bp / 100)}
                      </td>
                    )}
                    {situacao && (
                      <td role="cell" data-rotulo={item.situacao ? 'Situação' : undefined}>
                        {item.situacao && (
                          <span className={SELO[item.situacao]}>
                            {STATUS_COMPARATIVO_LABEL[item.situacao]}
                            {item.variacao_bp != null && <> · {formatarPctPontos(item.variacao_bp / 100)}</>}
                          </span>
                        )}
                      </td>
                    )}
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
      {insights.length > 0 && (
        <section className="surface-card" aria-labelledby="justos-ranking-insights">
          <h3 id="justos-ranking-insights" className="surface-card-title">Insights</h3>
          <ul className="insights-list">
            {insights.map(({ regra, texto }) => <li key={regra} className="insights-item">{texto}</li>)}
          </ul>
        </section>
      )}
      {dados.sem_producao != null && (
        <section className="surface-card" aria-labelledby="justos-sem-producao">
          <h3 id="justos-sem-producao" className="surface-card-title">Corretoras sem produção desde janeiro de 2026</h3>
          {dados.sem_producao.length > 0 ? (
            <>
              {faltantesSerie.length > 0 && <p className="chart-note">Nos meses com detalhe (faltam {listaMeses(faltantesSerie)}).</p>}
              <ul>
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
