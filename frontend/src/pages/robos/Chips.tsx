import type { ReactNode } from 'react';
import type { ResultadoRodada } from './api';
import type { Situacao } from './disparo';
import { horaEmSaoPaulo, RESULTADO_RODADA } from './robosUtils';

type Forma = 'ok' | 'erro' | 'aviso' | 'fila' | 'rodando' | 'neutro' | 'disparar' | 'seta';

const TRACOS: Record<Forma, ReactNode> = {
  ok: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <path d="m8.2 12.3 2.5 2.6 5.2-5.4" />
    </>
  ),
  erro: (
    <>
      <path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" />
      <path d="M12 9v4" />
      <path d="M12 17h.01" />
    </>
  ),
  aviso: (
    <>
      <rect x="3" y="3" width="18" height="18" rx="3" />
      <path d="M12 8v4.5" />
      <path d="M12 16h.01" />
    </>
  ),
  fila: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <path d="M12 7v5l3.2 2" />
    </>
  ),
  rodando: <path d="M21 12a9 9 0 1 1-6.2-8.56" />,
  neutro: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <path d="M8 12h8" />
    </>
  ),
  disparar: <polygon points="6 4 20 12 6 20 6 4" />,
  seta: <path d="m6 9 6 6 6-6" />,
};

export function Icone({ forma, tamanho = 16 }: { forma: Forma; tamanho?: number }) {
  return (
    <svg
      className={`robo-icone robo-icone-${forma}`}
      width={tamanho}
      height={tamanho}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.1"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {TRACOS[forma]}
    </svg>
  );
}

type TomBadge = 'success' | 'warn' | 'error' | 'neutral';

export function SeloEstado({
  tom,
  forma,
  children,
}: {
  tom: TomBadge;
  forma?: Forma;
  children: ReactNode;
}) {
  return (
    <span className={`badge badge-${tom}`}>
      {forma ? <Icone forma={forma} tamanho={14} /> : <span className="badge-dot" aria-hidden="true" />}
      <span>{children}</span>
    </span>
  );
}

const SITUACAO: Record<Situacao, { forma: Forma; tom: TomBadge; label: string }> = {
  na_fila: { forma: 'fila', tom: 'warn', label: 'Na fila' },
  rodando: { forma: 'rodando', tom: 'warn', label: 'Rodando' },
  pausado: { forma: 'aviso', tom: 'warn', label: 'Disparo pausado' },
  pronto: { forma: 'ok', tom: 'success', label: 'No ar' },
  precisa: { forma: 'erro', tom: 'error', label: 'Falhou' },
  rodou: { forma: 'ok', tom: 'success', label: 'Rodou agora' },
  ressalva: { forma: 'aviso', tom: 'warn', label: 'Com ressalva' },
  desligado: { forma: 'neutro', tom: 'neutral', label: 'Desligada' },
  em_dia: { forma: 'ok', tom: 'success', label: 'No ar' },
  sem_dados: { forma: 'neutro', tom: 'neutral', label: 'Sem dados' },
};

export function rotuloSituacao(s: Situacao, estado?: string): string {
  if (s === 'precisa' && estado === 'parado') return 'Parado';
  return SITUACAO[s].label;
}

export function ChipSituacao({ situacao, estado }: { situacao: Situacao; estado?: string }) {
  const { forma, tom } = SITUACAO[situacao];
  return (
    <SeloEstado tom={tom} forma={forma}>
      {rotuloSituacao(situacao, estado)}
    </SeloEstado>
  );
}

const RESULTADO: Record<ResultadoRodada, { forma: Forma; tom: TomBadge }> = {
  ok: { forma: 'ok', tom: 'success' },
  parcial: { forma: 'aviso', tom: 'warn' },
  erro: { forma: 'erro', tom: 'error' },
};

export function ChipResultado({ resultado }: { resultado: ResultadoRodada }) {
  const { forma, tom } = RESULTADO[resultado];
  return (
    <SeloEstado tom={tom} forma={forma}>
      {RESULTADO_RODADA[resultado]}
    </SeloEstado>
  );
}

/** Avisa que a leitura mais recente falhou e a tela mostra dados guardados. */
export function AvisoSemAtualizacao({ boaEm }: { boaEm: number }) {
  return (
    <p className="alert alert-warn" role="status">
      Dados de {horaEmSaoPaulo(boaEm)}, sem atualização.
    </p>
  );
}
