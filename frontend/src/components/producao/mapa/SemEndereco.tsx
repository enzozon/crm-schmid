import type { RegioesProducao } from '../../../api/producao';
import { Link } from '../../../router';
import { formatarMoeda2 as moeda } from '../../../utils/producaoFormat';
import { conta, oQueFalta, semEndereco } from './locais';

/** Quem não vira pino, por cidade, e a conta que fecha com a Visão Geral. */
export function SemEndereco({ dados }: { dados: RegioesProducao }) {
  const { total, cidades } = semEndereco(dados.ranking);
  return (
    <section className="chart-card" aria-label="Sem endereço exato">
      <h2 className="chart-card-title">Sem endereço exato ({total})</h2>
      {total > 0 && (
        <p className="chart-card-sub">
          Não viram pino para não aparecer em um lugar errado. Abra a cidade para ver o que falta.
        </p>
      )}
      <div className="sem-endereco">
        {cidades.map(({ cidade, itens, realizado }) => (
          <details key={cidade}>
            <summary>
              <span>
                {cidade} ({itens.length})
              </span>{' '}
              <strong>{moeda(realizado)}</strong>
            </summary>
            <ul>
              {itens.map((c) => (
                <li key={c.id}>
                  <span>
                    <Link className="corretor-link" to={`/corretores/${encodeURIComponent(c.id)}`}>
                      {c.nome}
                      <span className="sr-only">: abrir o cadastro</span>
                    </Link>
                    <small>{oQueFalta(c)}</small>
                  </span>
                  <span>{moeda(c.realizado)}</span>
                </li>
              ))}
            </ul>
          </details>
        ))}
      </div>
      <dl className="sem-endereco-conta" aria-label="Conta do mapa com a Visão Geral">
        {conta(dados).map(([rotulo, valor]) => (
          <div key={rotulo}>
            <dt>{rotulo}</dt>
            <dd>{moeda(valor)}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
