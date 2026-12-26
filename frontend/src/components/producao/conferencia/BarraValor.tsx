import { useState } from 'react';
import { centavos, reais, type Seguradora } from './textos';

const BARRAS = 50;
export const ESTADOS = [
  { id: 'bate', rotulo: 'Bate' },
  { id: 'nao_bate', rotulo: 'Não bate' },
  { id: 'falta_conferir', rotulo: 'Falta conferir' },
] as const;

/** Reparte as barras pelo valor (maiores restos); quem tem valor tem ao menos uma. */
export function repartir(valores: number[], barras = BARRAS): number[] {
  const total = valores.reduce((a, v) => a + v, 0);
  if (total <= 0) return valores.map(() => 0);
  const exatas = valores.map((v) => (v / total) * barras);
  const saida = exatas.map((e) => Math.max(1, Math.floor(e)));
  let sobra = barras - saida.reduce((a, n) => a + n, 0);
  const ordem = exatas.map((e, i) => ({ i, resto: e - Math.floor(e) })).sort((a, b) => b.resto - a.resto);
  for (let k = 0; sobra > 0; k = (k + 1) % ordem.length, sobra--) saida[ordem[k]!.i]!++;
  for (; sobra < 0; sobra++) saida[saida.indexOf(Math.max(...saida))]!--;
  return saida;
}

export function BarraValor({ seguradoras }: { seguradoras: Seguradora[] | null }) {
  const [foco, setFoco] = useState<string | null>(null);
  const contam = ESTADOS.flatMap((e) =>
    (seguradoras ?? []).filter((s) => s.estado === e.id && (centavos(s.valor) ?? 0) > 0)
      .map((s) => ({ ...s, rotulo: e.rotulo, cents: centavos(s.valor)! })));
  const partes = repartir(contam.map((s) => s.cents));
  const barras = contam.flatMap((s, i) => Array.from({ length: partes[i]! }, () => s));
  const visto = contam.find((s) => s.seguradora === foco);
  return (
    <div className="conf-barra-caixa">
      <div className="conf-barra" aria-hidden="true" onPointerLeave={() => setFoco(null)}>
        {barras.length === 0
          ? Array.from({ length: BARRAS }, (_, i) => <span key={i} data-estado="vazia" />)
          : barras.map((s, i) => (
            <span key={i} data-estado={s.estado} data-apagada={(foco && foco !== s.seguradora) || undefined}
              onPointerEnter={() => setFoco(s.seguradora)} onPointerDown={() => setFoco(s.seguradora)} />
          ))}
      </div>
      <div className="conf-legenda">
        {visto
          ? <span><i data-estado={visto.estado} />{visto.nome}: {reais(visto.cents)}, {visto.rotulo.toLowerCase()}</span>
          : ESTADOS.map((e) => <span key={e.id}><i data-estado={e.id} />{e.rotulo}</span>)}
      </div>
      {contam.length > 0 ? (
        <table className="sr-only">
          <caption>Valor por seguradora</caption>
          <thead><tr><th scope="col">Seguradora</th><th scope="col">Situação</th><th scope="col">Valor</th></tr></thead>
          <tbody>
            {contam.map((s) => (
              <tr key={s.seguradora}><th scope="row">{s.nome}</th><td>{s.rotulo}</td><td>{reais(s.cents)}</td></tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </div>
  );
}
