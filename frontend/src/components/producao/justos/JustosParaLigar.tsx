import { useState } from 'react';
import type { CotacoesJustos, FiltrosJustos, RankingJustos } from '../../../api/justos';
import { Link } from '../../../router';
import { formatarInteiro } from '../../../utils/producaoFormat';
import { NomeCorretora } from '../NomeCorretora';
import { ProducaoErro } from '../ProducaoStates';
import { mesAno } from './contas';
import { AvisoCotacoes } from './ValoresCotacoes';
import { montarListas, type ListaLigar } from './listas';
import { linkFicha } from './referencia';
import type { Consulta } from './useConsulta';

const PRIMEIRAS = 10;

const deConsulta = <T,>({ dados, falha }: Consulta<T>): T | null | undefined => falha ? null : dados;

export function JustosParaLigar({ ranking, fechado, cotacoes, filtros }: {
  ranking: RankingJustos;
  fechado: Consulta<RankingJustos>;
  cotacoes: Consulta<CotacoesJustos>;
  filtros: FiltrosJustos;
}) {
  const [codigo, setCodigo] = useState<ListaLigar['codigo']>('cairam');
  const [todas, setTodas] = useState(false);
  const listas = montarListas(ranking, deConsulta(fechado), deConsulta(cotacoes));
  const ativa = listas.find((l) => l.codigo === codigo)!;
  const usaCotacoes = codigo === 'cotam' || codigo === 'sem_cotacao';
  const nomes = todas ? ativa.itens : ativa.itens.slice(0, PRIMEIRAS);

  return (
    <section className="just-ligar" aria-labelledby="justos-para-ligar">
      <div>
        <h2 id="justos-para-ligar" className="just-secao-titulo">Para quem ligar</h2>
        <p className="surface-card-desc">
          Toque num número para ver os nomes. A mesma corretora pode estar em mais de uma lista.
          {ranking.mes_atual && ` Listas de ${mesAno(ranking.mes_atual)}, o último mês fechado até o escolhido.`}
        </p>
      </div>
      <div className="just-botoes" role="group" aria-label="Listas para ligar">
        {listas.map((l) => (
          <button key={l.codigo} type="button" aria-pressed={l.codigo === codigo}
            onClick={() => { setCodigo(l.codigo); setTodas(false); }}>
            {l.estado === 'ok' ? <strong>{formatarInteiro(l.itens.length)}</strong>
              : <em>{l.estado === 'carregando' ? '…' : 'sem dado'}</em>}
            {' '}{l.titulo}
          </button>
        ))}
      </div>
      <div className="surface-card">
        {usaCotacoes ? <AvisoCotacoes mes={{ consulta: cotacoes, mesCorrente: false }} />
          : codigo !== 'sem_producao' && fechado.falha && (
            <ProducaoErro mensagem="Não foi possível carregar a comparação dos meses." onRetry={fechado.repetir} />
          )}
        {ativa.nota && <p className="chart-note">{ativa.nota}</p>}
        {ativa.itens.length === 0 ? (
          <p className="just-lista-vazia">{ativa.estado === 'carregando' ? 'Carregando…' : ativa.vazio}</p>
        ) : (
          <ul className="just-nomes">
            {nomes.map((i) => (
              <li key={i.corretor_id}>
                <Link to={linkFicha(i.corretor_id, filtros)}><NomeCorretora nome={i.nome} /></Link>
                <span>{i.motivo}</span>
              </li>
            ))}
          </ul>
        )}
        {ativa.itens.length > PRIMEIRAS && (
          <button type="button" className="btn btn-secondary btn-sm just-ver-todas" onClick={() => setTodas(!todas)}>
            {todas ? `Ver só as ${PRIMEIRAS} primeiras` : `Ver todas as ${formatarInteiro(ativa.itens.length)}`}
          </button>
        )}
      </div>
    </section>
  );
}
