import { useEffect, useState } from 'react';
import {
  lerNaoVinculadasJustos, lerRankingJustos, type FiltrosJustos, type NaoVinculadasJustos, type RankingJustos,
} from '../../api/justos';
import { useAuth } from '../../auth/AuthContext';
import { JustosCorretorasLayout } from '../../components/producao/justos/JustosCorretorasLayout';
import { JustosNaoVinculadas, JustosRanking } from '../../components/producao/justos/JustosRanking';
import { mesAno } from '../../components/producao/justos/contas';
import {
  CAMINHO_CORRETORAS_JUSTOS, competenciasJustos, filtrosJustos, PREMIO_EMITIDO,
} from '../../components/producao/justos/referencia';
import { ProducaoErro, ProducaoSkeleton } from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { podeImportarProducao } from '../../utils/producaoFormat';

function ResultadoRanking({ competencia, periodo, busca, comercial, podeVerNaoVinculadas }: FiltrosJustos & {
  busca: string;
  comercial: boolean;
  podeVerNaoVinculadas: boolean;
}) {
  const [ranking, setRanking] = useState<RankingJustos>();
  const [naoVinculadas, setNaoVinculadas] = useState<NaoVinculadasJustos>();
  const [falhaRanking, setFalhaRanking] = useState(false);
  const [falhaNaoVinculadas, setFalhaNaoVinculadas] = useState(false);
  const [tentativaRanking, setTentativaRanking] = useState(0);
  const [tentativaNaoVinculadas, setTentativaNaoVinculadas] = useState(0);

  useEffect(() => {
    const controle = new AbortController();
    lerRankingJustos({ competencia, periodo }, controle.signal)
      .then((dados) => { if (!controle.signal.aborted) setRanking(dados); })
      .catch(() => { if (!controle.signal.aborted) setFalhaRanking(true); });
    return () => controle.abort();
  }, [competencia, periodo, tentativaRanking]);

  useEffect(() => {
    if (!podeVerNaoVinculadas) return;
    const controle = new AbortController();
    lerNaoVinculadasJustos({ competencia, periodo }, controle.signal)
      .then((dados) => { if (!controle.signal.aborted) setNaoVinculadas(dados); })
      .catch(() => { if (!controle.signal.aborted) setFalhaNaoVinculadas(true); });
    return () => controle.abort();
  }, [competencia, periodo, podeVerNaoVinculadas, tentativaNaoVinculadas]);

  return (
    <>
      {falhaRanking ? (
        <ProducaoErro mensagem="Não foi possível carregar o ranking da Justos." onRetry={() => {
          setFalhaRanking(false);
          setTentativaRanking((atual) => atual + 1);
        }} />
      ) : ranking ? (
        <JustosRanking dados={ranking} filtros={{ competencia, periodo }} busca={busca} comercial={comercial} />
      ) : <ProducaoSkeleton label="Carregando ranking da Justos…" />}
      {podeVerNaoVinculadas && (falhaNaoVinculadas ? (
        <ProducaoErro mensagem="Não foi possível carregar as não vinculadas da Justos." onRetry={() => {
          setFalhaNaoVinculadas(false);
          setTentativaNaoVinculadas((atual) => atual + 1);
        }} />
      ) : naoVinculadas ? <JustosNaoVinculadas dados={naoVinculadas} /> : (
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
  const trocar = (alteracao: Partial<FiltrosJustos>) => {
    navigate(`${CAMINHO_CORRETORAS_JUSTOS}?${new URLSearchParams({ ...filtros, ...alteracao })}`);
  };

  return (
    <JustosCorretorasLayout>
      <div className="detail-sections">
        <div>
          <h2 className="page-title">Ranking de corretoras</h2>
          <p className="surface-card-desc">{PREMIO_EMITIDO}</p>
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
        <ResultadoRanking key={`${user?.id}:${user?.papel}:${filtros.competencia}:${filtros.periodo}`} {...filtros}
          busca={busca} comercial={user?.papel === 'comercial'} podeVerNaoVinculadas={podeImportarProducao(user?.papel)} />
      </div>
    </JustosCorretorasLayout>
  );
}
