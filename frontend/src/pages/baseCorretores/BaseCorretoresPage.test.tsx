import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const SEGURADORAS = [
  { codigo: 'bradesco', nome: 'Bradesco', ordem: 1 },
  { codigo: 'suhai', nome: 'Suhai', ordem: 2 },
  { codigo: 'mapfre', nome: 'Mapfre', ordem: 3 },
  { codigo: 'zurich', nome: 'Zurich', ordem: 4 },
  { codigo: 'axa', nome: 'Axa', ordem: 5 },
];

const ITENS_BASE = [
  {
    id: '11111111-1111-4111-8111-111111111111',
    razao_social: 'ALPHA CORRETORA DE SEGUROS LTDA',
    nome_fantasia: 'Alpha Seguros',
    cidade: 'Vitória',
    uf: 'ES',
    susep_alerta: null,
    vinculos: {
      bradesco: { estado: 'confirmado', fonte: 'portal', texto_planilha: null },
      suhai: { estado: 'nao_achado_portal', fonte: 'portal', texto_planilha: null },
      mapfre: { estado: 'so_planilha', fonte: null, texto_planilha: 'em_processo' },
      zurich: { estado: 'outra_assessoria', fonte: null, texto_planilha: null },
      axa: { estado: 'sem_cadastro', fonte: null, texto_planilha: null },
    },
  },
  {
    id: '22222222-2222-4222-8222-222222222222',
    razao_social: 'BETA ADMINISTRADORA E CORRETORA LTDA',
    nome_fantasia: null,
    cidade: 'Vila Velha',
    uf: 'ES',
    susep_alerta: 'suspensa',
    vinculos: {},
  },
  {
    id: '33333333-3333-4333-8333-333333333333',
    razao_social: 'GAMA CONSULTORIA DE SEGUROS LTDA',
    nome_fantasia: 'Gama',
    cidade: 'Serra',
    uf: 'ES',
    susep_alerta: 'nao_encontrada',
    vinculos: {
      mapfre: { estado: 'so_planilha', fonte: null, texto_planilha: 'cadastrado' },
    },
  },
];

describe('BaseCorretoresPage (/base-corretores)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renderiza razão social, fantasia, 5 estados de célula e selos Sem SUSEP com tooltip', async () => {
    window.history.replaceState(null, '', '/base-corretores');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-1',
          nome: 'Ana Comercial',
          email: 'ana@exemplo.test',
          papel: 'comercial',
        });
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.includes('/base-corretores')) {
        return jsonResponse({ itens: ITENS_BASE, total: 3 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Base de Corretores' }),
    ).toBeInTheDocument();
    expect(await screen.findByText('3 corretoras')).toBeInTheDocument();

    // Linha Alpha: razão social completa, fantasia embaixo, sem selo Sem SUSEP, 5 estados
    const alphaLink = screen.getByRole('link', { name: 'ALPHA CORRETORA DE SEGUROS LTDA' });
    const alphaRow = alphaLink.closest('tr')!;
    expect(within(alphaRow).getByText('Alpha Seguros')).toBeInTheDocument();
    expect(within(alphaRow).getByText('Vitória/ES')).toBeInTheDocument();
    expect(within(alphaRow).queryByText('Sem SUSEP')).not.toBeInTheDocument();

    const confirmado = within(alphaRow).getByLabelText('Bradesco: Confirmado (portal)');
    expect(confirmado).toHaveTextContent('✓');
    expect(confirmado).toHaveClass('base-vcell-confirmado');

    const naoAchado = within(alphaRow).getByLabelText('Suhai: Não achado no portal');
    expect(naoAchado).toHaveTextContent('⚠');
    expect(naoAchado).toHaveClass('base-vcell-nao-achado');

    const soPlanilha = within(alphaRow).getByText('em processo');
    expect(soPlanilha).toHaveClass('base-vcell-planilha');

    const oa = within(alphaRow).getByLabelText('Zurich: Outra assessoria');
    expect(oa).toHaveTextContent('OA');
    expect(oa).toHaveClass('base-vcell-oa');

    const semCadastro = within(alphaRow).getByLabelText('Axa: Sem cadastro');
    expect(semCadastro).toHaveTextContent('·');
    expect(semCadastro).toHaveClass('base-vcell-sem');

    // Linha Beta: selo vermelho Sem SUSEP com tooltip "suspensa"
    const betaRow = screen
      .getByRole('link', { name: 'BETA ADMINISTRADORA E CORRETORA LTDA' })
      .closest('tr')!;
    const seloSuspensa = within(betaRow).getByText('Sem SUSEP');
    expect(seloSuspensa).toHaveClass('base-susep-badge');
    expect(seloSuspensa).toHaveAttribute('title', expect.stringMatching(/suspensa/i));

    // Linha Gama: selo vermelho Sem SUSEP com tooltip "não encontrada" e texto_planilha "cadastrado"
    const gamaRow = screen
      .getByRole('link', { name: 'GAMA CONSULTORIA DE SEGUROS LTDA' })
      .closest('tr')!;
    const seloNaoEncontrada = within(gamaRow).getByText('Sem SUSEP');
    expect(seloNaoEncontrada).toHaveAttribute('title', expect.stringMatching(/não encontrada/i));
    expect(within(gamaRow).getByText('cadastrado')).toHaveClass('base-vcell-planilha');

    // Legenda curta embaixo da tabela
    expect(
      screen.getByLabelText('Legenda dos estados por seguradora'),
    ).toBeInTheDocument();
  });

  it('aplica filtros de busca, seguradora e situação na consulta à API', async () => {
    window.history.replaceState(null, '', '/base-corretores');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-1',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.includes('/base-corretores')) {
        return jsonResponse({ itens: [ITENS_BASE[0]], total: 1 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('link', { name: 'ALPHA CORRETORA DE SEGUROS LTDA' }),
    ).toBeInTheDocument();

    const segSelect = screen.getByLabelText('Seguradora');
    fireEvent.change(segSelect, { target: { value: 'bradesco' } });

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(/\/base-corretores\?.*seguradora=bradesco/),
        expect.anything(),
      );
    });

    const sitSelect = screen.getByLabelText('Situação');
    fireEvent.change(sitSelect, { target: { value: 'nao_achado_portal' } });

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(
          /\/base-corretores\?.*seguradora=bradesco.*situacao=nao_achado_portal/,
        ),
        expect.anything(),
      );
    });

    const searchInput = screen.getByLabelText('Buscar por nome ou CNPJ');
    fireEvent.change(searchInput, { target: { value: 'alpha' } });
    fireEvent.submit(searchInput.closest('form')!);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(/\/base-corretores\?.*busca=alpha/),
        expect.anything(),
      );
    });
  });

  it('bloqueia acesso de corretor externo e redireciona para /portal', async () => {
    window.history.replaceState(null, '', '/base-corretores');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-corr',
          nome: 'Corretor Externo',
          email: 'corr@exemplo.test',
          papel: 'corretor',
        });
      }
      if (url.includes('/portal/')) {
        return jsonResponse({ aceito: true, termo_versao: '1' });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/portal');
    });
    expect(
      screen.queryByRole('heading', { name: 'Base de Corretores' }),
    ).not.toBeInTheDocument();
  });
});
