/* Escrita a partir do comportamento do beUI. Aviso MIT em ./LICENCAS.md. */
import { useState } from 'react';
import './comum.css';
import type { Estado } from './Sanfona';

const BARRAS = 50;

export interface ItemBarra {
  id: string;
  nome: string;
  estado: Estado;
  /** Peso na barra (inteiro, como centavos). Sem valor positivo, fica de fora. */
  valor: number;
  /** O valor já formatado, para a legenda e a tabela. */
  texto: string;
}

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

/** `estados` dá a ordem das barras e a legenda; `titulo` e `coluna` nomeiam a tabela do leitor de tela. */
export function BarraValor({ itens, estados, titulo, coluna }: {
  itens: ItemBarra[]; estados: readonly { id: Exclude<Estado, 'fora'>; rotulo: string }[]; titulo: string; coluna: string;
}) {
  const [foco, setFoco] = useState<string | null>(null);
  const contam = estados.flatMap((e) =>
    itens.filter((s) => s.estado === e.id && s.valor > 0).map((s) => ({ ...s, rotulo: e.rotulo })));
  const partes = repartir(contam.map((s) => s.valor));
  const barras = contam.flatMap((s, i) => Array.from({ length: partes[i]! }, () => s));
  const visto = contam.find((s) => s.id === foco);
  return (
    <div className="peca-barra-caixa">
      <div className="peca-barra" aria-hidden="true" onPointerLeave={() => setFoco(null)}>
        {barras.length === 0
          ? Array.from({ length: BARRAS }, (_, i) => <span key={i} data-estado="vazia" />)
          : barras.map((s, i) => (
            <span key={i} data-estado={s.estado} data-apagada={(foco && foco !== s.id) || undefined}
              onPointerEnter={() => setFoco(s.id)} onPointerDown={() => setFoco(s.id)} />
          ))}
      </div>
      <div className="peca-legenda">
        {visto
          ? <span><i data-estado={visto.estado} />{visto.nome}: {visto.texto}, {visto.rotulo.toLowerCase()}</span>
          : estados.map((e) => <span key={e.id}><i data-estado={e.id} />{e.rotulo}</span>)}
      </div>
      {contam.length > 0 ? (
        <table className="sr-only">
          <caption>{titulo}</caption>
          <thead><tr><th scope="col">{coluna}</th><th scope="col">Situação</th><th scope="col">Valor</th></tr></thead>
          <tbody>
            {contam.map((s) => (
              <tr key={s.id}><th scope="row">{s.nome}</th><td>{s.rotulo}</td><td>{s.texto}</td></tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </div>
  );
}
