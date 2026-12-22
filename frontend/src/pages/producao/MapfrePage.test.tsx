import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { components } from '../../api/schema';
import { MapfreResumo } from './MapfrePage';

const completa: components['schemas']['ColetaMapfre'] = {
  versao: 1,
  escopo: 'todos',
  execucao_id: '39a8bd2d-734c-48b1-82e0-2f3376a96c1e',
  coletado_em: '2026-02-12T18:00:00Z',
  estado: 'completa',
  inicio: '2026-02-01',
  fim: '2026-02-12',
  propostas_portal: 2,
  linhas_verificadas: 2,
  fora_periodo: 0,
  apolices_distintas: 2,
  premio_liquido_centavos: 22_000,
  dias: { '2026-02-09': { emissoes: 2, premio_liquido_centavos: 22_000 } },
};
const parcial: typeof completa = {
  ...completa,
  estado: 'parcial',
  fim: '2026-02-13',
  propostas_portal: 3,
  linhas_verificadas: 1,
  apolices_distintas: 1,
  premio_liquido_centavos: 10_000,
  dias: { '2026-02-09': { emissoes: 1, premio_liquido_centavos: 10_000 } },
};

describe('Produção MAPFRE', () => {
  it('mantém o valor oficial quando a última tentativa é parcial', () => {
    render(<MapfreResumo posicao={{ competencia: completa.inicio, oficial: completa, ultima_tentativa: parcial }} />);
    expect(screen.getByText(/220,00/)).toBeInTheDocument();
    expect(screen.queryByText(/100,00/)).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('1 de 3 propostas conferidas');
  });

  it('exibe ausência de posição oficial se só houver uma coleta parcial', () => {
    render(<MapfreResumo posicao={{ competencia: completa.inicio, oficial: null, ultima_tentativa: parcial }} />);
    expect(screen.getByText('Nenhuma coleta completa nesta competência.')).toBeInTheDocument();
    expect(screen.queryByText(/100,00/)).not.toBeInTheDocument();
  });
});
