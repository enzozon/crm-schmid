import type { Ref } from 'react';
import { formatarCurto, formatarMoeda2 as moeda } from '../../../utils/producaoFormat';
import { raioArea } from './camadas';
import { APROXIMADO, doTrecho, temPino, type Area, type porBairro } from './locais';

const quantas = (n: number) => `${n} ${n === 1 ? 'corretora' : 'corretoras'}`;

/** O que aparece ao tocar numa área. Quem tem pino leva até ele. */
export function ListaArea({
  area,
  selecionar,
}: {
  area: Area;
  selecionar: (id: string) => void;
}) {
  return (
    <>
      <p className="google-area-valor">
        <strong>{moeda(area.realizado)}</strong> · {quantas(area.itens.length)}
      </p>
      <h4>{area.itens.length > 3 ? 'As três maiores' : 'Corretoras'}</h4>
      <ol className="google-lista">
        {area.itens.slice(0, 3).map((c) => {
          const linha = (
            <>
              <span>
                {c.nome}
                {doTrecho(c) && <small>{APROXIMADO}</small>}
              </span>{' '}
              <strong>{moeda(c.realizado)}</strong>
            </>
          );
          return (
            <li key={c.id}>
              {temPino(c) ? (
                <button type="button" onClick={() => selecionar(c.id)}>
                  {linha}
                </button>
              ) : (
                <div>{linha}</div>
              )}
            </li>
          );
        })}
      </ol>
    </>
  );
}

export function LegendaCalor({
  versao,
  pico,
  maximo,
}: {
  versao: 'mancha' | 'bairros';
  pico: number | null;
  maximo: number;
}) {
  if (versao === 'mancha')
    return (
      <div className="mapa-legenda">
        <span>Produção somada em cada mancha</span>
        <span>
          {pico === null ? 'Menos' : 'R$ 0'} <i className="google-escala" />{' '}
          {pico === null ? 'Mais' : `cerca de ${formatarCurto(pico)}`}
        </span>
      </div>
    );
  return (
    <div className="mapa-legenda">
      <span>Produção pelo tamanho do círculo; de longe, bairros vizinhos somados</span>
      {maximo > 0 &&
        [maximo / 10, maximo].map((valor, i) => (
          <span key={i}>
            <i
              className="google-area"
              style={{ width: 2 * raioArea(valor, maximo), height: 2 * raioArea(valor, maximo) }}
            />{' '}
            {formatarCurto(valor)}
          </span>
        ))}
    </div>
  );
}

const QUANTOS = 8;

export function Bairros({
  calor: { areas, semBairro },
  aberta,
  ir,
  ref,
}: {
  calor: ReturnType<typeof porBairro>;
  aberta: string | null;
  ir: (area: Area) => void;
  ref: Ref<HTMLElement>;
}) {
  if (!areas.length && !semBairro.n) return null;
  return (
    <section className="google-bairros" aria-label="Bairros de maior produção" ref={ref}>
      <h3>Bairros de maior produção</h3>
      <ol className="google-lista">
        {areas.slice(0, QUANTOS).map((a) => (
          <li key={a.chave}>
            <button
              type="button"
              data-chave={a.chave}
              aria-pressed={a.chave === aberta}
              onClick={() => ir(a)}
            >
              <span>
                {a.bairro}
                <small>
                  {a.municipio} · {quantas(a.itens.length)}
                </small>
              </span>{' '}
              <strong>{moeda(a.realizado)}</strong>
            </button>
          </li>
        ))}
      </ol>
      {semBairro.n > 0 && (
        <p className="kpi-sub">
          Sem o nome do bairro no cadastro: {quantas(semBairro.n)}, {moeda(semBairro.realizado)}.
        </p>
      )}
    </section>
  );
}
