import { useState } from 'react';
import './comum.css';
import type { Estado } from './Sanfona';

const CENTRO = 76;
const RAIO = 58;
const TRACO = 20;
const FOLGA_PADRAO = 3.2;
const ANGULO_MINIMO = 8;

export interface ItemBarra {
  id: string;
  nome: string;
  estado: Estado;
  /** Peso na rosca (inteiro, como centavos). Sem valor positivo, fica de fora. */
  valor: number;
  /** O valor já formatado, para a lista e a tabela. */
  texto: string;
  /** Linha de apoio abaixo do nome na lista. */
  detalhe?: string;
  /** Rótulo curto do selo quando diferir do rótulo do estado. */
  selo?: string;
}

export interface EstadoBarra {
  id: Exclude<Estado, 'fora'>;
  rotulo: string;
}

export interface FatiaRosca {
  inicio: number;
  fim: number;
  pct: number;
}

/**
 * Calcula ângulos da rosca 360° garantindo piso visível para fatias menores que 1%
 * sem distorcer o percentual real, mesmo com muitos itens.
 */
export function calcularFatias(valores: number[]): FatiaRosca[] {
  const total = valores.reduce((a, v) => a + (v > 0 ? v : 0), 0);
  if (valores.length === 0 || total <= 0) return [];
  if (valores.length === 1) {
    return [{ inicio: 0, fim: 360, pct: 100 }];
  }

  const n = valores.length;
  const folga = Math.min(FOLGA_PADRAO, 72 / n);
  const util = 360 - folga * n;
  const minimo = Math.min(ANGULO_MINIMO, util / (n * 1.5));

  const fixos = new Set<number>();
  const angulos = new Array<number>(n).fill(0);

  while (true) {
    const restante = util - fixos.size * minimo;
    let somaRestante = 0;
    for (let i = 0; i < n; i++) {
      if (!fixos.has(i)) somaRestante += valores[i]!;
    }
    if (somaRestante <= 0) break;

    let travou = false;
    for (let i = 0; i < n; i++) {
      if (fixos.has(i)) continue;
      const proporcional = (valores[i]! / somaRestante) * restante;
      if (proporcional < minimo) {
        fixos.add(i);
        angulos[i] = minimo;
        travou = true;
      }
    }
    if (!travou) {
      for (let i = 0; i < n; i++) {
        if (!fixos.has(i)) {
          angulos[i] = (valores[i]! / somaRestante) * restante;
        }
      }
      break;
    }
  }

  let cursor = 0;
  return valores.map((v, i) => {
    const inicio = cursor;
    const fim = inicio + angulos[i]!;
    cursor = fim + folga;
    return { inicio, fim, pct: (v / total) * 100 };
  });
}

/** Formata o percentual real sem arredondar fatias positivas pequenas para 0,0%. */
export function formatarPercentual(pct: number): string {
  if (pct > 0 && pct < 0.01) return '< 0,01%';
  if (pct < 100 && Math.round(pct * 10) === 1000) return '> 99,9%';
  if (pct > 0 && Math.round(pct * 10) === 0) {
    return `${pct.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`;
  }
  return `${pct.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
}

function polar(cx: number, cy: number, r: number, deg: number): [number, number] {
  const rad = ((deg - 90) * Math.PI) / 180;
  return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
}

function arcoSvg(cx: number, cy: number, r: number, inicio: number, fim: number): string {
  const [x1, y1] = polar(cx, cy, r, inicio);
  const [x2, y2] = polar(cx, cy, r, fim);
  const grande = fim - inicio > 180 ? 1 : 0;
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${grande} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}

function IconeEstado({ estado }: { estado: Exclude<Estado, 'fora'> }) {
  if (estado === 'ok') {
    return (
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M3.5 8.5 6.5 11.5 12.5 4.5" />
      </svg>
    );
  }
  if (estado === 'ruim') {
    return (
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M8 4v4.5" />
        <circle cx="8" cy="11.5" r="0.8" fill="currentColor" stroke="none" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" aria-hidden="true">
      <circle cx="8" cy="8" r="5" />
      <path d="M8 5.3V8l2 1.2" />
    </svg>
  );
}

/** `estados` dá a ordem das fatias e o tom; `titulo` e `coluna` nomeiam a tabela do leitor de tela. */
export function BarraValor({
  itens,
  estados,
  titulo,
  coluna,
  centro,
  cabecalho,
}: {
  itens: ItemBarra[];
  estados: readonly EstadoBarra[];
  titulo: string;
  coluna: string;
  centro?: { valor: string; rotulo?: string };
  cabecalho?: string;
}) {
  const [foco, setFoco] = useState<string | null>(null);
  const contam = estados.flatMap((e) =>
    itens
      .filter((s) => s.estado === e.id && s.valor > 0)
      .map((s) => ({ ...s, estado: e.id, rotulo: s.selo ?? e.rotulo, rotuloTabela: e.rotulo })),
  );
  const fatias = calcularFatias(contam.map((s) => s.valor));
  const muitos = contam.length >= 5;

  const centroTexto = centro ?? (
    contam.length === 0
      ? { valor: 'Sem valor', rotulo: 'total zerado' }
      : contam.length === 1
        ? { valor: contam[0]!.texto, rotulo: '100,0% do total' }
        : { valor: `${contam.length} itens`, rotulo: 'no total' }
  );

  return (
    <div className="peca-barra-caixa" data-muitos={muitos || undefined}>
      {cabecalho ? <h2 className="peca-rosca-cabecalho">{cabecalho}</h2> : null}
      <div className="peca-rosca-layout">
        <div className="peca-rosca-caixa" onPointerLeave={() => setFoco(null)}>
          <svg viewBox="0 0 152 152" aria-hidden="true">
            {fatias.length === 0 ? (
              <circle
                cx={CENTRO}
                cy={CENTRO}
                r={RAIO}
                fill="none"
                stroke="var(--bg-surface-hover)"
                strokeWidth={TRACO}
              />
            ) : fatias.length === 1 ? (
              <circle
                cx={CENTRO}
                cy={CENTRO}
                r={RAIO}
                fill="none"
                stroke="var(--peca-cor)"
                strokeWidth={TRACO}
                data-estado={contam[0]!.estado}
              />
            ) : (
              contam.map((s, i) => {
                const fatia = fatias[i]!;
                return (
                  <path
                    key={s.id}
                    d={arcoSvg(CENTRO, CENTRO, RAIO, fatia.inicio, fatia.fim)}
                    fill="none"
                    stroke="var(--peca-cor)"
                    strokeWidth={TRACO}
                    strokeLinecap="butt"
                    data-estado={s.estado}
                    data-apagada={(foco && foco !== s.id) || undefined}
                    onPointerEnter={() => setFoco(s.id)}
                  />
                );
              })
            )}
          </svg>
          <div className="peca-rosca-centro">
            <strong>{centroTexto.valor}</strong>
            {centroTexto.rotulo ? <span>{centroTexto.rotulo}</span> : null}
          </div>
        </div>

        {contam.length > 0 ? (
          <ul className="peca-rosca-lista" aria-hidden="true" onPointerLeave={() => setFoco(null)}>
            {contam.map((s, i) => (
              <li
                key={s.id}
                className="peca-rosca-item"
                data-estado={s.estado}
                data-apagada={(foco && foco !== s.id) || undefined}
                onPointerEnter={() => setFoco(s.id)}
              >
                <span className="peca-rosca-cor" aria-hidden="true" />
                <div className="peca-rosca-info">
                  <div className="peca-rosca-nome-linha">
                    <span className="peca-rosca-nome">{s.nome}</span>
                    <span className="peca-selo" data-estado={s.estado}>
                      <IconeEstado estado={s.estado} />
                      <span>{s.rotulo}</span>
                    </span>
                  </div>
                  {s.detalhe ? <span className="peca-rosca-detalhe">{s.detalhe}</span> : null}
                </div>
                <div className="peca-rosca-valores">
                  <strong>{s.texto}</strong>
                  <span>{formatarPercentual(fatias[i]!.pct)}</span>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="peca-rosca-vazio">Nenhum item com valor positivo para exibir.</p>
        )}
      </div>

      {contam.length > 0 ? (
        <table className="sr-only">
          <caption>{titulo}</caption>
          <thead>
            <tr>
              <th scope="col">{coluna}</th>
              <th scope="col">Situação</th>
              <th scope="col">Valor</th>
              <th scope="col">Participação</th>
            </tr>
          </thead>
          <tbody>
            {contam.map((s, i) => (
              <tr key={s.id}>
                <th scope="row">{s.detalhe ? `${s.nome} (${s.detalhe})` : s.nome}</th>
                <td>{s.rotuloTabela}</td>
                <td>{s.texto}</td>
                <td>{formatarPercentual(fatias[i]!.pct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </div>
  );
}
