import { useEffect, useRef, useState } from 'react';
import type { RegioesProducao } from '../../../api/producao';
import { Link } from '../../../router';
import { formatarMoeda2 as moeda, formatarPctPontos as pct } from '../../../utils/producaoFormat';
import { APROXIMADO, doTrecho, oQueFalta, temPino, type Corretora } from './locais';
import { normalizar } from './modelo';
import './ranking.css';

const FORA = 'fora_es';
const SEM = 'sem_localizacao';

function local(c: Corretora) {
  if (c.grupo === FORA) return 'Fora do ES';
  if (c.grupo === SEM) return 'Sem localização';
  return c.regiao ?? '—';
}

function posicao(valor: number | null) {
  return valor === null ? '—' : `${valor}º`;
}

function avisoLocalizacao(c: Corretora) {
  if (c.grupo === FORA) return 'Fica fora do Espírito Santo e não aparece no mapa.';
  if (doTrecho(c))
    return 'Pino vazado, com número aproximado: marca o trecho da rua, não o endereço exato.';
  if (!temPino(c)) return `Sem endereço exato: não tem pino no mapa. ${oQueFalta(c)}.`;
  return null;
}

function Ficha({
  corretora: c,
  focar,
  fechar,
}: {
  corretora: Corretora;
  focar: boolean;
  fechar: () => void;
}) {
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (focar) titulo.current?.focus();
  }, [c.id, focar]);
  const aviso = avisoLocalizacao(c);
  const itens = [
    ['Produção', moeda(c.realizado)],
    ['Meta', moeda(c.objetivo)],
    ['% da meta', pct(c.pct_real_obj)],
    ['Crescimento', pct(c.cresc, 1, true)],
    ['Posição geral', posicao(c.posicao_geral)],
    ['Posição na região', posicao(c.posicao_regiao)],
  ];
  return (
    <section
      className="ranking-ficha"
      aria-label={`Ficha de ${c.nome}${doTrecho(c) ? `, ${APROXIMADO}` : ''}`}
      onKeyDown={(e) => {
        if (e.key === 'Escape') fechar();
      }}
    >
      <div className="ranking-ficha-topo">
        <h3 ref={titulo} tabIndex={-1}>
          {c.nome}
        </h3>
        <button type="button" className="btn btn-ghost btn-sm" onClick={fechar}>
          Fechar
        </button>
      </div>
      <p className="kpi-sub">
        {[c.municipio, local(c), c.responsavel_nome].filter(Boolean).join(' · ')}
      </p>
      {c.endereco && <p className="kpi-sub">{c.endereco}</p>}
      <dl>
        {itens.map(([rotulo, valor]) => (
          <div key={rotulo}>
            <dt>{rotulo}</dt>
            <dd>{valor}</dd>
          </div>
        ))}
      </dl>
      {aviso && <p className="ranking-aviso">{aviso}</p>}
      <Link
        className="corretor-link"
        to={`/producao/bradesco/corretoras/${encodeURIComponent(c.id)}`}
      >
        Abrir ficha completa
      </Link>
    </section>
  );
}

export function RankingCorretoras({
  dados,
  busca,
  setBusca,
  selecionada,
  selecionar,
}: {
  dados: RegioesProducao;
  busca: string;
  setBusca: (busca: string) => void;
  selecionada: string | null;
  selecionar: (id: string | null) => void;
}) {
  const [filtro, setFiltro] = useState('');
  // Escolhida no mapa, a ficha abre aqui sem tirar o foco nem rolar a página.
  const [daLista, setDaLista] = useState<string | null>(null);
  const lista = useRef<HTMLUListElement>(null);
  const ranking: Corretora[] = dados.ranking;
  const regioes = [
    ...new Set(ranking.flatMap((c) => (c.grupo === 'regiao' && c.regiao ? [c.regiao] : []))),
  ].sort((a, b) => a.localeCompare(b, 'pt-BR'));
  // Trocar a divisão regional troca os nomes: um filtro que sumiu volta para "todas".
  const regiao = filtro === FORA || filtro === SEM || regioes.includes(filtro) ? filtro : '';
  const termo = normalizar(busca);
  const linhas = ranking.filter(
    (c) =>
      (!termo || normalizar(c.nome).includes(termo)) &&
      (!regiao || (c.grupo === 'regiao' ? c.regiao : c.grupo) === regiao),
  );
  const atual = ranking.find((c) => c.id === selecionada);

  function fechar() {
    const id = selecionada;
    selecionar(null);
    setDaLista(null);
    lista.current?.querySelector<HTMLElement>(`[data-id="${id}"]`)?.focus();
  }

  return (
    <section className="chart-card ranking" aria-label="Ranking de corretoras">
      <h2 className="chart-card-title">Ranking de corretoras</h2>
      <input
        type="search"
        autoComplete="off"
        name="corretora"
        className="input"
        aria-label="Buscar corretora por nome"
        placeholder="Buscar corretora…"
        value={busca}
        onChange={(e) => setBusca(e.target.value)}
      />
      <select
        className="select"
        aria-label="Região do ranking"
        value={regiao}
        onChange={(e) => setFiltro(e.target.value)}
      >
        <option value="">Todas as regiões</option>
        {regioes.map((r) => (
          <option key={r}>{r}</option>
        ))}
        <option value={FORA}>Fora do ES</option>
        <option value={SEM}>Sem localização</option>
      </select>
      <p className="chart-card-sub" role="status">
        {linhas.length === 0
          ? 'Nenhuma corretora encontrada'
          : termo || regiao
            ? `${linhas.length} ${linhas.length === 1 ? 'resultado' : 'resultados'}`
            : 'Escolha uma corretora para ver a ficha'}
      </p>
      {atual && <Ficha corretora={atual} focar={daLista === atual.id} fechar={fechar} />}
      <ul className="ranking-lista" ref={lista}>
        {linhas.map((c) => (
          <li key={c.id}>
            <button
              type="button"
              className="ranking-linha"
              data-id={c.id}
              aria-pressed={c.id === selecionada}
              onClick={() => {
                setDaLista(c.id);
                selecionar(c.id);
              }}
            >
              <span className="ranking-posicao">
                <span className="sr-only">Posição geral </span>
                {posicao(c.posicao_geral)}
              </span>
              <span className="ranking-nome">
                {c.nome}
                <small>
                  {c.grupo === 'regiao' && c.posicao_regiao !== null
                    ? `${posicao(c.posicao_regiao)} em ${local(c)}`
                    : local(c)}
                  {doTrecho(c) && ` · ${APROXIMADO}`}
                </small>
              </span>
              <span className="ranking-valor">
                {moeda(c.realizado)}
                <small>
                  Meta {pct(c.pct_real_obj)} · Cresc. {pct(c.cresc, 1, true)}
                </small>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
