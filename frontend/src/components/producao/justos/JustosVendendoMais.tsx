import { useState } from 'react';
import type { FiltrosJustos, RankingJustos } from '../../../api/justos';
import { Link } from '../../../router';
import { formatarInteiro } from '../../../utils/producaoFormat';
import { NomeCorretora } from '../NomeCorretora';
import { ProducaoVazio } from '../ProducaoStates';
import { dinheiro, percentual } from './contas';
import { AvisoCotacoes, ValorConversao, ValorCotacoes, type CotacoesDoMes } from './ValoresCotacoes';
import { FORMULA_CONVERSAO } from './cotacoes';
import { queVenderam } from './listas';
import { linkFicha, normalizar } from './referencia';

const DESTAQUES = 3;
const PRIMEIRAS = 10;

export function JustosVendendoMais({ dados, filtros, busca, comercial, cotacoes }: {
  dados: RankingJustos;
  filtros: FiltrosJustos;
  busca: string;
  comercial: boolean;
  cotacoes: CotacoesDoMes;
}) {
  const [todas, setTodas] = useState(false);
  const noAno = filtros.periodo === 'ano';
  const mesFaltando = !noAno && dados.competencias_sem_detalhe.length > 0;
  const termo = normalizar(busca.trim());
  const vendem = mesFaltando ? [] : queVenderam(dados);
  const maior = vendem[0]?.premio_centavos ?? 0;
  const destaques = termo ? [] : vendem.slice(0, DESTAQUES);
  const demais = termo ? vendem.filter((i) => normalizar(i.nome).includes(termo))
    : vendem.slice(DESTAQUES, todas ? undefined : PRIMEIRAS);
  const quando = noAno ? 'no ano' : 'no mês';

  if (destaques.length === 0 && demais.length === 0) {
    return (
      <ProducaoVazio
        titulo={vendem.length > 0 ? 'Nenhuma corretora encontrada' : 'Nenhuma corretora no ranking'}
        descricao={vendem.length > 0 ? 'Só aparecem as que venderam no período. Ajuste o nome na busca.'
          : mesFaltando ? 'O detalhamento da competência selecionada está faltando.'
          : 'Não há registros de corretoras para o período selecionado.'}
      />
    );
  }

  return (
    <>
      {destaques.length > 0 && (
        <ol className="just-podio" aria-label="As três que mais vendem">
          {destaques.map((i) => (
            <li key={i.corretor_id} className="surface-card">
              <h3>{i.posicao}º <Link to={linkFicha(i.corretor_id, filtros)}><NomeCorretora nome={i.nome} /></Link></h3>
              <p className="just-podio-valor">{dinheiro(i.premio_centavos)}</p>
              <dl>
                <dt>Apólices {quando}</dt><dd>{formatarInteiro(i.quantidade)}</dd>
                {!noAno && (
                  <>
                    <dt>Cotações no mês</dt><dd><ValorCotacoes mes={cotacoes} corretorId={i.corretor_id} /></dd>
                    <dt>Conversão</dt><dd><ValorConversao mes={cotacoes} corretorId={i.corretor_id} /></dd>
                  </>
                )}
              </dl>
            </li>
          ))}
        </ol>
      )}
      {demais.length > 0 && (
        <div className="table-wrap">
          <table role="table" className="data-table just-mais">
            <caption className="sr-only">Ranking de corretoras da Justos</caption>
            <thead role="rowgroup">
              <tr role="row">
                <th scope="col">{comercial ? 'Posição na carteira' : 'Posição'}</th>
                <th scope="col">Corretora</th>
                <th scope="col">Produção {quando}</th>
                <th scope="col" className="num-col">Apólices</th>
                {!noAno && <th scope="col" className="num-col">Cotações</th>}
                {!noAno && <th scope="col" className="num-col">Conversão</th>}
              </tr>
            </thead>
            <tbody role="rowgroup">
              {demais.map((i) => (
                <tr role="row" key={i.corretor_id}>
                  <td role="cell" className="just-mais-pos">{i.posicao}º</td>
                  <td role="cell" className="just-mais-nome">
                    <Link to={linkFicha(i.corretor_id, filtros)}><NomeCorretora nome={i.nome} /></Link>
                  </td>
                  <td role="cell" className="just-mais-producao" data-rotulo="Produção">
                    <strong>{dinheiro(i.premio_centavos)}</strong>
                    <span className="just-mais-barra" aria-hidden="true"
                      style={{ width: `${Math.max(percentual(i.premio_centavos, maior) ?? 0, 0)}%` }} />
                  </td>
                  <td role="cell" className="num-col" data-rotulo="Apólices">{formatarInteiro(i.quantidade)}</td>
                  {!noAno && (
                    <td role="cell" className="num-col" data-rotulo="Cotações">
                      <ValorCotacoes mes={cotacoes} corretorId={i.corretor_id} />
                    </td>
                  )}
                  {!noAno && (
                    <td role="cell" className="num-col" data-rotulo="Conversão">
                      <ValorConversao mes={cotacoes} corretorId={i.corretor_id} />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!termo && vendem.length > PRIMEIRAS && (
        <button type="button" className="btn btn-secondary just-ver-todas" onClick={() => setTodas(!todas)}>
          {todas ? `Ver só as ${PRIMEIRAS} primeiras` : `Ver todas as ${formatarInteiro(vendem.length)} corretoras`}
        </button>
      )}
      {noAno ? <p className="chart-note">Cotações e conversão são por mês: escolha Mês no período para ver.</p> : (
        <>
          <AvisoCotacoes mes={cotacoes} />
          <p className="chart-note">{FORMULA_CONVERSAO}</p>
        </>
      )}
    </>
  );
}
