import { animate, motion, MotionConfigContext, useMotionValue, useReducedMotion, useTransform } from 'motion/react';
import { useContext, useEffect, useRef, useState, type PointerEvent } from 'react';
import './comum.css';
import type { Estado } from './Sanfona';

const CENTRO = 100;
const RAIO_EXT = 90;
const RAIO_INT = 73;
const RAIO_MEDIO = (RAIO_EXT + RAIO_INT) / 2;
const TRACO = RAIO_EXT - RAIO_INT;
const RAIO_CANTO = 3.5;
const FOLGA_PADRAO = 3.2;
const ANGULO_MINIMO = 8;
const DURACAO_ENTRADA = 0.85;
const EASE_SUAVE: [number, number, number, number] = [0.22, 1, 0.36, 1];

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

function polarRad(cx: number, cy: number, r: number, rad: number): [number, number] {
  const a = rad - Math.PI / 2;
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}

/** Setor anelar com cantos arredondados contido estritamente em [inicioDeg, fimDeg]. */
function setorAnelarSvg(
  cx: number,
  cy: number,
  rInt: number,
  rExt: number,
  inicioDeg: number,
  fimDeg: number,
  raioCanto: number,
): string {
  const spanDeg = fimDeg - inicioDeg;
  if (spanDeg <= 0.1) return '';

  const spanRad = (spanDeg * Math.PI) / 180;
  const inicioRad = (inicioDeg * Math.PI) / 180;
  const fimRad = (fimDeg * Math.PI) / 180;

  const s = Math.sin(Math.min(spanRad * 0.42, Math.PI / 2 - 0.01));
  const maxRInt = s > 0 ? (rInt * s) / (1 - s) : 0;
  const r = Math.min(raioCanto, (rExt - rInt) * 0.44, maxRInt);

  if (r < 0.35) {
    const [ox1, oy1] = polarRad(cx, cy, rExt, inicioRad);
    const [ox2, oy2] = polarRad(cx, cy, rExt, fimRad);
    const [ix2, iy2] = polarRad(cx, cy, rInt, fimRad);
    const [ix1, iy1] = polarRad(cx, cy, rInt, inicioRad);
    const grande = spanRad > Math.PI ? 1 : 0;
    return [
      `M ${ox1.toFixed(2)} ${oy1.toFixed(2)}`,
      `A ${rExt} ${rExt} 0 ${grande} 1 ${ox2.toFixed(2)} ${oy2.toFixed(2)}`,
      `L ${ix2.toFixed(2)} ${iy2.toFixed(2)}`,
      `A ${rInt} ${rInt} 0 ${grande} 0 ${ix1.toFixed(2)} ${iy1.toFixed(2)}`,
      'Z',
    ].join(' ');
  }

  const deltaExt = Math.asin(r / (rExt - r));
  const deltaInt = Math.asin(r / (rInt + r));
  const radExtSide = Math.sqrt(rExt * rExt - 2 * rExt * r);
  const radIntSide = Math.sqrt(rInt * rInt + 2 * rInt * r);

  const [p1x, p1y] = polarRad(cx, cy, radExtSide, inicioRad);
  const [p2x, p2y] = polarRad(cx, cy, rExt, inicioRad + deltaExt);
  const [p3x, p3y] = polarRad(cx, cy, rExt, fimRad - deltaExt);
  const [p4x, p4y] = polarRad(cx, cy, radExtSide, fimRad);
  const [p5x, p5y] = polarRad(cx, cy, radIntSide, fimRad);
  const [p6x, p6y] = polarRad(cx, cy, rInt, fimRad - deltaInt);
  const [p7x, p7y] = polarRad(cx, cy, rInt, inicioRad + deltaInt);
  const [p8x, p8y] = polarRad(cx, cy, radIntSide, inicioRad);

  const grandeExt = fimRad - deltaExt - (inicioRad + deltaExt) > Math.PI ? 1 : 0;
  const grandeInt = fimRad - deltaInt - (inicioRad + deltaInt) > Math.PI ? 1 : 0;
  const rf = r.toFixed(2);

  return [
    `M ${p1x.toFixed(2)} ${p1y.toFixed(2)}`,
    `A ${rf} ${rf} 0 0 1 ${p2x.toFixed(2)} ${p2y.toFixed(2)}`,
    `A ${rExt} ${rExt} 0 ${grandeExt} 1 ${p3x.toFixed(2)} ${p3y.toFixed(2)}`,
    `A ${rf} ${rf} 0 0 1 ${p4x.toFixed(2)} ${p4y.toFixed(2)}`,
    `L ${p5x.toFixed(2)} ${p5y.toFixed(2)}`,
    `A ${rf} ${rf} 0 0 1 ${p6x.toFixed(2)} ${p6y.toFixed(2)}`,
    `A ${rInt} ${rInt} 0 ${grandeInt} 0 ${p7x.toFixed(2)} ${p7y.toFixed(2)}`,
    `A ${rf} ${rf} 0 0 1 ${p8x.toFixed(2)} ${p8y.toFixed(2)}`,
    'Z',
  ].join(' ');
}

interface NumeroCentro {
  prefixo: string;
  valor: number;
  casas: number;
  sufixo: string;
}

function analisarNumeroCentro(texto: string): NumeroCentro | null {
  const m = texto.match(/^([^\d-]*)(-?\d{1,3}(?:\.\d{3})*(?:,\d+)?|-?\d+(?:,\d+)?)(.*)$/);
  if (!m) return null;
  const bruto = m[2]!;
  const num = Number(bruto.replace(/\./g, '').replace(',', '.'));
  if (!Number.isFinite(num)) return null;
  const parteDecimal = bruto.split(',')[1];
  return {
    prefixo: m[1]!,
    valor: num,
    casas: parteDecimal ? parteDecimal.length : 0,
    sufixo: m[3]!,
  };
}

function formatarNumeroCentro(base: NumeroCentro, n: number): string {
  const valorSeguro = base.casas === 0 ? Math.round(n) : n;
  const formatado = valorSeguro.toLocaleString('pt-BR', {
    minimumFractionDigits: base.casas,
    maximumFractionDigits: base.casas,
  });
  return `${base.prefixo}${formatado}${base.sufixo}`;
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

interface FatiaRoscaProps {
  id: string;
  estado: Exclude<Estado, 'fora'>;
  inicio: number;
  fim: number;
  animarEntrada: boolean;
  atraso: number;
  duracao: number;
  reduzido: boolean;
  ativa: boolean;
  apagada: boolean;
  onEntrarPonteiro: (e: PointerEvent<SVGPathElement>) => void;
  onAlternarToque: () => void;
}

function FatiaRoscaSvg({
  estado,
  inicio,
  fim,
  animarEntrada,
  atraso,
  duracao,
  reduzido,
  ativa,
  apagada,
  onEntrarPonteiro,
  onAlternarToque,
}: FatiaRoscaProps) {
  const [entradaInicial] = useState(() => ({ animar: animarEntrada, atraso, duracao }));
  const faseRef = useRef<'novo' | 'entrando' | 'pronto'>('novo');
  const mvInicio = useMotionValue(inicio);
  const mvFim = useMotionValue(reduzido ? fim : inicio);
  const d = useTransform([mvInicio, mvFim], ([a, b]) =>
    setorAnelarSvg(CENTRO, CENTRO, RAIO_INT, RAIO_EXT, a as number, b as number, RAIO_CANTO),
  );

  useEffect(() => {
    if (reduzido) {
      mvInicio.jump(inicio);
      mvFim.jump(fim);
      faseRef.current = 'pronto';
      return;
    }

    if (faseRef.current !== 'pronto') {
      faseRef.current = 'entrando';
      const usarEntrada = entradaInicial.animar;
      const c1 = animate(mvInicio, inicio, { duration: 0 });
      const c2 = animate(mvFim, fim, {
        duration: usarEntrada ? entradaInicial.duracao : 0.36,
        delay: usarEntrada ? entradaInicial.atraso : 0,
        ease: EASE_SUAVE,
        onComplete: () => {
          faseRef.current = 'pronto';
        },
      });
      return () => {
        c1.stop();
        c2.stop();
      };
    }

    const c1 = animate(mvInicio, inicio, { duration: 0.38, ease: EASE_SUAVE });
    const c2 = animate(mvFim, fim, { duration: 0.38, ease: EASE_SUAVE });
    return () => {
      c1.stop();
      c2.stop();
    };
  }, [inicio, fim, reduzido, mvInicio, mvFim, entradaInicial]);

  return (
    <motion.path
      d={d}
      fill="var(--peca-cor)"
      data-estado={estado}
      data-ativa={ativa || undefined}
      data-apagada={apagada || undefined}
      animate={reduzido ? undefined : { scale: ativa ? 1.032 : 1 }}
      transition={reduzido ? { duration: 0 } : { duration: 0.18, ease: EASE_SUAVE }}
      onPointerEnter={onEntrarPonteiro}
      onClick={onAlternarToque}
    />
  );
}

function useMovimentoReduzido(): boolean {
  const { reducedMotion } = useContext(MotionConfigContext);
  const motionReduzido = Boolean(useReducedMotion());
  const [mediaReduzido, setMediaReduzido] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
      : false,
  );

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const aoMudar = () => setMediaReduzido(mq.matches);
    aoMudar();
    mq.addEventListener?.('change', aoMudar);
    return () => mq.removeEventListener?.('change', aoMudar);
  }, []);

  if (reducedMotion === 'always') return true;
  return motionReduzido || mediaReduzido;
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
  const [hoverId, setHoverId] = useState<string | null>(null);
  const [selecionadoId, setSelecionadoId] = useState<string | null>(null);
  const [focoTecladoId, setFocoTecladoId] = useState<string | null>(null);
  const [jaEntrou, setJaEntrou] = useState(false);
  const caixaRef = useRef<HTMLDivElement>(null);
  const ultimoFoiPonteiroRef = useRef(false);
  const reduzido = useMovimentoReduzido();

  const contam = estados.flatMap((e) =>
    itens
      .filter((s) => s.estado === e.id && s.valor > 0)
      .map((s) => ({ ...s, estado: e.id, rotulo: s.selo ?? e.rotulo, rotuloTabela: e.rotulo })),
  );
  const fatias = calcularFatias(contam.map((s) => s.valor));
  const muitos = contam.length >= 5;

  const animarEntrada = contam.length > 0 && !jaEntrou && !reduzido;
  // Item que saiu do filtro perde o destaque guardado: se voltar, não reaparece destacado.
  const presente = (id: string | null) => (id && contam.some((s) => s.id === id) ? id : null);
  const selecionadoAtivo = presente(selecionadoId);
  const hoverAtivo = presente(hoverId);
  const focoTecladoAtivo = presente(focoTecladoId);
  if (selecionadoId !== selecionadoAtivo) setSelecionadoId(null);
  if (hoverId !== hoverAtivo) setHoverId(null);
  if (focoTecladoId !== focoTecladoAtivo) setFocoTecladoId(null);

  useEffect(() => {
    if (contam.length === 0 || jaEntrou) return;
    const timer = setTimeout(() => {
      setJaEntrou(true);
    }, 80);
    return () => clearTimeout(timer);
  }, [contam.length, jaEntrou]);

  // Tocar fora da peça ou Escape desfaz o destaque fixado.
  useEffect(() => {
    if (!selecionadoAtivo) return;
    const aoTocarFora = (e: globalThis.PointerEvent) => {
      if (caixaRef.current && !caixaRef.current.contains(e.target as Node)) {
        setSelecionadoId(null);
      }
    };
    // Clicar na fatia não move o foco para dentro da peça: o Escape é ouvido no documento.
    const aoEscapar = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape') setSelecionadoId(null);
    };
    document.addEventListener('pointerdown', aoTocarFora);
    document.addEventListener('keydown', aoEscapar);
    return () => {
      document.removeEventListener('pointerdown', aoTocarFora);
      document.removeEventListener('keydown', aoEscapar);
    };
  }, [selecionadoAtivo]);

  const centroBase = centro ?? (
    contam.length === 0
      ? { valor: 'Sem valor', rotulo: 'total zerado' }
      : contam.length === 1
        ? { valor: contam[0]!.texto, rotulo: '100,0% do total' }
        : { valor: `${contam.length} itens`, rotulo: 'no total' }
  );

  const [animandoTotal, setAnimandoTotal] = useState<{ alvo: string; texto: string } | null>(null);
  const ultimoTotalRef = useRef<{ texto: string; parsed: NumeroCentro | null }>({
    texto: centroBase.valor,
    parsed: analisarNumeroCentro(centroBase.valor),
  });
  const totalEntrouRef = useRef(false);

  useEffect(() => {
    const novoTexto = centroBase.valor;
    const novoParsed = analisarNumeroCentro(novoTexto);

    if (reduzido || contam.length === 0 || !novoParsed) {
      ultimoTotalRef.current = { texto: novoTexto, parsed: novoParsed };
      if (contam.length > 0) {
        const t = setTimeout(() => {
          totalEntrouRef.current = true;
        }, 60);
        return () => clearTimeout(t);
      }
      return;
    }

    const anterior = ultimoTotalRef.current;
    const primeiraEntrada = !totalEntrouRef.current;

    let inicioNumero: number | null = null;
    let duracaoNumero = 0.38;

    if (primeiraEntrada) {
      if (novoParsed.valor > 0) {
        inicioNumero =
          novoParsed.casas === 0
            ? Math.max(1, Math.round(novoParsed.valor * 0.65))
            : novoParsed.valor * 0.72;
      } else {
        inicioNumero = novoParsed.valor;
      }
      duracaoNumero = 0.72;
    } else if (
      anterior.texto !== novoTexto &&
      anterior.parsed &&
      anterior.parsed.prefixo === novoParsed.prefixo &&
      anterior.parsed.sufixo.trim().slice(0, 4) === novoParsed.sufixo.trim().slice(0, 4)
    ) {
      inicioNumero = anterior.parsed.valor;
      duracaoNumero = 0.38;
    }

    const marcarEntrou = setTimeout(() => {
      totalEntrouRef.current = true;
      ultimoTotalRef.current = { texto: novoTexto, parsed: novoParsed };
    }, 60);

    if (inicioNumero === null || inicioNumero === novoParsed.valor) {
      return () => clearTimeout(marcarEntrou);
    }

    const controle = animate(inicioNumero, novoParsed.valor, {
      duration: duracaoNumero,
      ease: EASE_SUAVE,
      onUpdate: (v) => setAnimandoTotal({ alvo: novoTexto, texto: formatarNumeroCentro(novoParsed, v) }),
      onComplete: () => setAnimandoTotal(null),
    });

    return () => {
      clearTimeout(marcarEntrou);
      controle.stop();
      // Sem isto, parar no meio com o mesmo total deixaria um valor parcial no centro.
      setAnimandoTotal(null);
    };
  }, [centroBase.valor, contam.length, reduzido]);

  const totalExibido = !reduzido && animandoTotal?.alvo === centroBase.valor ? animandoTotal.texto : centroBase.valor;
  const candidatoAtivo = hoverAtivo ?? selecionadoAtivo ?? focoTecladoAtivo;
  const indiceAtivo = candidatoAtivo ? contam.findIndex((s) => s.id === candidatoAtivo) : -1;
  const itemAtivo = indiceAtivo >= 0 ? contam[indiceAtivo]! : null;
  const fatiaAtiva = indiceAtivo >= 0 ? fatias[indiceAtivo]! : null;
  const ativoId = itemAtivo?.id ?? null;

  const entrarPonteiro = (id: string) => (e: PointerEvent<Element>) => {
    if (e.pointerType !== 'touch') {
      setHoverId(id);
    }
  };

  const sairPonteiro = (e: PointerEvent<Element>) => {
    if (e.pointerType !== 'touch') {
      setHoverId(null);
    }
  };

  const alternarSelecao = (id: string) => {
    setSelecionadoId((atual) => (atual === id ? null : id));
  };

  const duracaoMinima = Math.min(0.22, DURACAO_ENTRADA / Math.max(fatias.length, 1));

  return (
    <div
      ref={caixaRef}
      className="peca-barra-caixa"
      data-muitos={muitos || undefined}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && (selecionadoAtivo || focoTecladoAtivo || hoverAtivo)) {
          setSelecionadoId(null);
          setFocoTecladoId(null);
          setHoverId(null);
        }
      }}
    >
      {cabecalho ? <h2 className="peca-rosca-cabecalho">{cabecalho}</h2> : null}
      <div className="peca-rosca-layout">
        <div className="peca-rosca-caixa" onPointerLeave={sairPonteiro}>
          <svg viewBox="0 0 200 200" aria-hidden="true">
            {fatias.length === 0 ? (
              <circle
                cx={CENTRO}
                cy={CENTRO}
                r={RAIO_MEDIO}
                fill="none"
                stroke="var(--bg-surface-hover)"
                strokeWidth={TRACO}
              />
            ) : fatias.length === 1 ? (
              <motion.circle
                cx={CENTRO}
                cy={CENTRO}
                r={RAIO_MEDIO}
                fill="none"
                stroke="var(--peca-cor)"
                strokeWidth={TRACO}
                data-estado={contam[0]!.estado}
                data-ativa={ativoId === contam[0]!.id || undefined}
                initial={animarEntrada ? { pathLength: 0, rotate: -90 } : { rotate: -90 }}
                animate={{
                  pathLength: 1,
                  rotate: -90,
                  scale: ativoId === contam[0]!.id && !reduzido ? 1.028 : 1,
                }}
                transition={reduzido ? { duration: 0 } : { duration: 0.72, ease: EASE_SUAVE }}
                onPointerEnter={entrarPonteiro(contam[0]!.id)}
                onClick={() => alternarSelecao(contam[0]!.id)}
              />
            ) : (
              <>
                <circle
                  className="peca-rosca-trilha"
                  cx={CENTRO}
                  cy={CENTRO}
                  r={RAIO_MEDIO}
                  fill="none"
                  strokeWidth={TRACO}
                />
                {contam.map((s, i) => {
                  const fatia = fatias[i]!;
                  const atraso = (fatia.inicio / 360) * (DURACAO_ENTRADA - duracaoMinima);
                  const fimTempo = Math.min(
                    DURACAO_ENTRADA,
                    Math.max(atraso + duracaoMinima, (fatia.fim / 360) * DURACAO_ENTRADA),
                  );
                  const duracao = Math.max(duracaoMinima, fimTempo - atraso);
                  const estaAtiva = ativoId === s.id;
                  const estaApagada = Boolean(ativoId && ativoId !== s.id);
                  return (
                    <FatiaRoscaSvg
                      key={s.id}
                      id={s.id}
                      estado={s.estado}
                      inicio={fatia.inicio}
                      fim={fatia.fim}
                      animarEntrada={animarEntrada}
                      atraso={atraso}
                      duracao={duracao}
                      reduzido={reduzido}
                      ativa={estaAtiva}
                      apagada={estaApagada}
                      onEntrarPonteiro={entrarPonteiro(s.id)}
                      onAlternarToque={() => alternarSelecao(s.id)}
                    />
                  );
                })}
              </>
            )}
          </svg>

          <motion.div
            className="peca-rosca-centro"
            data-destaque={itemAtivo ? 'true' : undefined}
            initial={animarEntrada ? { opacity: 0, scale: 0.94 } : false}
            animate={{ opacity: 1, scale: 1 }}
            transition={reduzido ? { duration: 0 } : { duration: 0.45, delay: 0.08, ease: EASE_SUAVE }}
          >
            {itemAtivo && fatiaAtiva ? (
              <>
                <span className="peca-rosca-centro-nome">{itemAtivo.nome}</span>
                <strong data-longo={itemAtivo.texto.length > 11 || undefined}>{itemAtivo.texto}</strong>
                <span className="peca-rosca-centro-pct" data-estado={itemAtivo.estado}>
                  {formatarPercentual(fatiaAtiva.pct)}
                </span>
              </>
            ) : (
              <>
                <strong data-longo={centroBase.valor.length > 11 || undefined}>{totalExibido}</strong>
                {centroBase.rotulo ? <span>{centroBase.rotulo}</span> : null}
              </>
            )}
          </motion.div>
        </div>

        {contam.length > 0 ? (
          <ul className="peca-rosca-lista" onPointerLeave={sairPonteiro}>
            {contam.map((s, i) => {
              const pctTexto = formatarPercentual(fatias[i]!.pct);
              const estaAtiva = ativoId === s.id;
              const estaApagada = Boolean(ativoId && ativoId !== s.id);
              const selecionado = selecionadoAtivo === s.id;
              return (
                <li
                  key={s.id}
                  className="peca-rosca-item"
                  data-estado={s.estado}
                  data-ativo={estaAtiva || undefined}
                  data-apagada={estaApagada || undefined}
                  data-selecionado={selecionado || undefined}
                >
                  <button
                    type="button"
                    className="peca-rosca-botao"
                    aria-pressed={selecionado}
                    aria-label={`${s.nome}, ${s.rotulo}, ${s.texto}, ${pctTexto}`}
                    onPointerDown={() => {
                      ultimoFoiPonteiroRef.current = true;
                    }}
                    onPointerEnter={entrarPonteiro(s.id)}
                    onFocus={() => {
                      const veioDePonteiro = ultimoFoiPonteiroRef.current;
                      ultimoFoiPonteiroRef.current = false;
                      if (!veioDePonteiro) {
                        setFocoTecladoId(s.id);
                      }
                    }}
                    onBlur={() => {
                      ultimoFoiPonteiroRef.current = false;
                      setFocoTecladoId((atual) => (atual === s.id ? null : atual));
                    }}
                    onKeyDown={() => {
                      ultimoFoiPonteiroRef.current = false;
                    }}
                    onClick={() => alternarSelecao(s.id)}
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
                      <span>{pctTexto}</span>
                    </div>
                  </button>
                </li>
              );
            })}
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
