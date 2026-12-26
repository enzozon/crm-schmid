import { useState } from 'react';
import {
  lerCotacoesJustos, lerNaoVinculadasJustos, lerRankingJustos, lerRankingJustosDoMes, type FiltrosJustos,
} from '../../api/justos';
import { useAuth } from '../../auth/AuthContext';
import { IconChevronDown } from '../../components/Icons';
import { JustosCorretorasLayout } from '../../components/producao/justos/JustosCorretorasLayout';
import { JustosParaLigar } from '../../components/producao/justos/JustosParaLigar';
import { JustosNaoVinculadas, JustosRanking } from '../../components/producao/justos/JustosRanking';
import { JustosVendendoMais } from '../../components/producao/justos/JustosVendendoMais';
import { mesAno } from '../../components/producao/justos/contas';
import {
  CAMINHO_CORRETORAS_JUSTOS, competenciasJustos, filtrosJustos,
} from '../../components/producao/justos/referencia';
import { listaMeses } from '../../components/producao/justos/textos';
import { useConsulta } from '../../components/producao/justos/useConsulta';
import { ProducaoErro, ProducaoSkeleton } from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { podeImportarProducao } from '../../utils/producaoFormat';

const rankingDoAno = (competencia: string, signal: AbortSignal) => lerRankingJustos({ competencia, periodo: 'ano' }, signal);
const naoVinculadasDoMes = (competencia: string, signal: AbortSignal) => lerNaoVinculadasJustos({ competencia, periodo: 'mes' }, signal);
const naoVinculadasDoAno = (competencia: string, signal: AbortSignal) => lerNaoVinculadasJustos({ competencia, periodo: 'ano' }, signal);

function Resultado({ competencia, periodo, busca, comercial, podeVerNaoVinculadas, mesCorrente }: Required<FiltrosJustos> & {
  busca: string;
  comercial: boolean;
  podeVerNaoVinculadas: boolean;
  mesCorrente: boolean;
}) {
  const [detalhe, setDetalhe] = useState(false);
  const filtros = { competencia, periodo };
  const noAno = periodo === 'ano';
  const ranking = useConsulta(noAno ? rankingDoAno : lerRankingJustosDoMes, competencia);
  const naoVinculadas = useConsulta(noAno ? naoVinculadasDoAno : naoVinculadasDoMes, podeVerNaoVinculadas ? competencia : null);
  const cotacoes = useConsulta(lerCotacoesJustos, noAno ? null : competencia);
  // "Para quem ligar" olha o último mês fechado; quando é o da tela, vale a mesma resposta.
  const ultimoFechado = ranking.dados?.mes_atual;
  const mesmoMes = !noAno && ultimoFechado === competencia;
  const outroFechado = useConsulta(lerRankingJustosDoMes, mesmoMes ? null : ultimoFechado);
  const outrasCotacoes = useConsulta(lerCotacoesJustos, mesmoMes ? null : ultimoFechado);

  const { dados } = ranking;
  const faltantes = dados?.competencias_sem_detalhe ?? [];

  return (
    <>
      {ranking.falha ? (
        <ProducaoErro mensagem="Não foi possível carregar o ranking da Justos." onRetry={ranking.repetir} />
      ) : dados ? (
        <>
          {faltantes.length > 0 && (
            <p className="alert alert-warn" role="status">
              {noAno ? `ano incompleto: faltam ${listaMeses(faltantes)}` : `${listaMeses(faltantes)} faltando`}
            </p>
          )}
          <JustosVendendoMais dados={dados} filtros={filtros} busca={busca} comercial={comercial}
            cotacoes={{ consulta: cotacoes, mesCorrente }} />
          <JustosParaLigar ranking={dados} filtros={filtros}
            fechado={mesmoMes ? ranking : outroFechado} cotacoes={mesmoMes ? cotacoes : outrasCotacoes} />
          <section className="surface-card just-recolhida">
            <button type="button" className="just-abrir" aria-expanded={detalhe} onClick={() => setDetalhe(!detalhe)}>
              <span className="chart-card-title">Mais números do ranking</span>
              <span className="just-seta" aria-hidden="true">{IconChevronDown}</span>
            </button>
            {detalhe && (
              <div className="just-recolhida-corpo">
                <JustosRanking dados={dados} filtros={filtros} busca={busca} comercial={comercial} />
              </div>
            )}
          </section>
        </>
      ) : <ProducaoSkeleton label="Carregando ranking da Justos…" />}
      {podeVerNaoVinculadas && (naoVinculadas.falha ? (
        <ProducaoErro mensagem="Não foi possível carregar as não vinculadas da Justos." onRetry={naoVinculadas.repetir} />
      ) : naoVinculadas.dados ? <JustosNaoVinculadas dados={naoVinculadas.dados} /> : (
        <p role="status" className="chart-note">Carregando corretoras não vinculadas…</p>
      ))}
    </>
  );
}

export function JustosCorretorasPage() {
  useDocumentTitle('Produção · Justos · Corretoras');
  const { user } = useAuth();
  const { location, navigate } = useRouter();
  const [busca, setBusca] = useState('');
  const competencias = competenciasJustos();
  const filtros = filtrosJustos(location.search, competencias);
  const comercial = user?.papel === 'comercial';
  const trocar = (alteracao: Partial<FiltrosJustos>) => {
    navigate(`${CAMINHO_CORRETORAS_JUSTOS}?${new URLSearchParams({ ...filtros, ...alteracao })}`);
  };

  return (
    <JustosCorretorasLayout>
      <div className="detail-sections">
        <div className="just-topo">
          <div>
            <h2 className="page-title">Quem está vendendo mais</h2>
            <p className="surface-card-desc">
              {comercial ? 'Na sua carteira, por prêmio' : 'Prêmio'} emitido {filtros.periodo === 'ano' ? 'no ano até' : 'em'}{' '}
              {mesAno(filtros.competencia)}, sem descontar cancelamentos
            </p>
          </div>
          <div className="filter-toolbar">
          <select aria-label="Período" className="select prod-select" value={filtros.periodo}
            onChange={(e) => trocar({ periodo: e.target.value === 'ano' ? 'ano' : 'mes' })}>
            <option value="mes">Mês</option>
            <option value="ano">Ano</option>
          </select>
          <select aria-label="Competência" className="select prod-select" value={filtros.competencia}
            onChange={(e) => trocar({ competencia: e.target.value })}>
            {competencias.map((mes) => (
              <option key={mes} value={mes}>{filtros.periodo === 'ano' ? 'Até ' : ''}{mesAno(mes)}</option>
            ))}
          </select>
          <input aria-label="Buscar por nome" placeholder="Buscar por nome" type="search"
            className="input prod-search-input" value={busca} onChange={(e) => setBusca(e.target.value)} />
          </div>
        </div>
        <Resultado key={`${user?.id}:${user?.papel}:${filtros.competencia}:${filtros.periodo}`} {...filtros}
          busca={busca} comercial={comercial} mesCorrente={filtros.competencia === competencias[0]}
          podeVerNaoVinculadas={podeImportarProducao(user?.papel)} />
      </div>
    </JustosCorretorasLayout>
  );
}
