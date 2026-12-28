import { useState, type ReactNode } from 'react';
import type { components } from '../../../api/schema';
import { reais } from '../../../pages/metas/api';
import { formatarInteiro } from '../../../utils/producaoFormat';
import { IconSearch } from '../../Icons';
import { normalizar } from '../justos/referencia';
import { comSinal, queVale } from './textos';

type Linha = components['schemas']['LinhaSuhai'];
type LinhaCorretora = components['schemas']['LinhaCorretoraSuhai'];
type LinhaSemCorretora = components['schemas']['LinhaSemCorretoraSuhai'];

const LIMITE = 10;

interface Grupo { chave: string; nome: string; apolice?: Linha; endosso?: Linha }

/** Uma linha por corretora (ou código), da maior para a menor em valor de apólices. */
function agrupar<T extends Linha>(linhas: T[], chave: (l: T) => string, nome: (l: T) => string): Grupo[] {
  const grupos = new Map<string, Grupo>();
  for (const l of linhas) {
    const g = grupos.get(chave(l)) ?? { chave: chave(l), nome: nome(l) };
    g[l.documento] = l;
    grupos.set(g.chave, g);
  }
  // Sem apólice no mês fica depois de quem tem, inclusive de valor negativo.
  const valor = (g: Grupo) => (g.apolice ? queVale(g.apolice).valor_centavos : -Infinity);
  return [...grupos.values()].sort((a, b) => (valor(b) > valor(a) ? 1 : valor(b) < valor(a) ? -1 : a.nome.localeCompare(b.nome)));
}

function Celulas({ linha, nome, barra }: { linha?: Linha; nome: string; barra?: number }) {
  const ajuste = linha?.ajuste;
  return (
    <>
      <td role="cell" className="num-col" data-rotulo={nome}>
        {linha ? formatarInteiro(queVale(linha).quantidade) : '—'}
      </td>
      <td role="cell" className="num-col suhai-valor" data-rotulo={`Valor ${nome === 'Apólices' ? 'das apólices' : 'dos endossos'}`}>
        <span>
          {linha ? <strong>{reais(queVale(linha).valor_centavos)}</strong> : '—'}
          {ajuste && (ajuste.valor_centavos || ajuste.quantidade) ? (
            <small>
              ajuste {ajuste.quantidade ? `${comSinal(formatarInteiro(ajuste.quantidade), ajuste.quantidade)} · ` : ''}
              {comSinal(reais(ajuste.valor_centavos), ajuste.valor_centavos)}
            </small>
          ) : null}
          {barra !== undefined ? (
            <span className="suhai-trilho" aria-hidden="true"><span style={{ width: `${barra}%` }} /></span>
          ) : null}
        </span>
      </td>
    </>
  );
}

function Tabela({ legenda, coluna, grupos, posicao }: {
  legenda: string; coluna: string; grupos: Grupo[];
  /** Só no ranking: posição na lista inteira, que a busca não muda. */
  posicao?: { de: (chave: string) => number; maior: number };
}) {
  return (
    <div className="table-wrap">
      <table role="table" className="data-table tabela-bloco-movel suhai-tabela">
        <caption className="sr-only">{legenda}</caption>
        <thead role="rowgroup">
          <tr role="row">
            {posicao ? <th role="columnheader" scope="col">Posição</th> : null}
            <th role="columnheader" scope="col">{coluna}</th>
            <th role="columnheader" scope="col" className="num-col">Apólices</th>
            <th role="columnheader" scope="col" className="num-col">Valor das apólices</th>
            <th role="columnheader" scope="col" className="num-col">Endossos</th>
            <th role="columnheader" scope="col" className="num-col">Valor dos endossos</th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          {grupos.map((g) => (
            <tr role="row" key={g.chave}>
              {posicao ? <td role="cell" className="suhai-pos" data-rotulo="Posição">{posicao.de(g.chave)}º</td> : null}
              <td role="cell" className="suhai-nome" data-rotulo={coluna}>{g.nome}</td>
              <Celulas linha={g.apolice} nome="Apólices"
                barra={posicao && (posicao.maior > 0
                  ? Math.max(0, (g.apolice ? queVale(g.apolice).valor_centavos : 0) / posicao.maior * 100) : 0)} />
              <Celulas linha={g.endosso} nome="Endossos" />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Cartao({ id, titulo, sub, acao, children }: {
  id: string; titulo: string; sub: string; acao?: ReactNode; children: ReactNode;
}) {
  return (
    <section className="chart-card suhai-cartao" aria-labelledby={id}>
      <div className="chart-card-head">
        <div>
          <h2 id={id} className="chart-card-title">{titulo}</h2>
          <p className="chart-card-sub">{sub}</p>
        </div>
        {acao}
      </div>
      {children}
    </section>
  );
}

export function RankingSuhai({ linhas }: { linhas: LinhaCorretora[] }) {
  const [busca, setBusca] = useState('');
  const [todas, setTodas] = useState(false);
  const grupos = agrupar(linhas, (l) => l.corretor_id, (l) => l.nome);
  const posicoes = new Map(grupos.map((g, i) => [g.chave, i + 1]));
  const termo = normalizar(busca.trim());
  const achadas = grupos.filter((g) => normalizar(g.nome).includes(termo));
  const visiveis = termo || todas ? achadas : achadas.slice(0, LIMITE);
  return (
    <Cartao id="suhai-ranking" titulo="Por corretora"
      sub="Em ordem pelo valor das apólices. Endossos aparecem em colunas próprias."
      acao={grupos.length > 0 ? (
        <div className="search-wrap suhai-busca">
          <span className="search-wrap-icon" aria-hidden="true">{IconSearch}</span>
          <input className="input" type="search" aria-label="Buscar corretora" placeholder="Buscar corretora"
            value={busca} onChange={(e) => setBusca(e.target.value)} />
        </div>
      ) : null}>
      {achadas.length === 0 ? (
        <p className="chart-card-sub" role="status">
          {grupos.length === 0 ? 'Nenhuma corretora com produção neste mês.' : 'Nenhuma corretora com esse nome.'}
        </p>
      ) : (
        <Tabela legenda="Produção Suhai por corretora" coluna="Corretora" grupos={visiveis}
          posicao={{
            de: (chave) => posicoes.get(chave) ?? 0,
            maior: Math.max(0, ...grupos.map((g) => (g.apolice ? queVale(g.apolice).valor_centavos : 0))),
          }} />
      )}
      {!termo && grupos.length > LIMITE ? (
        <button type="button" className="btn btn-secondary btn-sm suhai-mais" aria-expanded={todas}
          onClick={() => setTodas(!todas)}>
          {todas ? `Ver só as ${LIMITE} primeiras` : `Ver todas (${grupos.length})`}
        </button>
      ) : null}
    </Cartao>
  );
}

export function SemCorretoraSuhai({ linhas }: { linhas: LinhaSemCorretora[] }) {
  if (linhas.length === 0) return null;
  return (
    <Cartao id="suhai-sem-corretora" titulo="Sem corretora"
      sub="Códigos da Suhai ainda sem corretora no CRM. Eles contam no total do mês.">
      <Tabela legenda="Produção Suhai sem corretora" coluna="Código na Suhai"
        grupos={agrupar(linhas, (l) => l.codigo, (l) => l.codigo)} />
    </Cartao>
  );
}
