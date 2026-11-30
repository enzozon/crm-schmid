import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { CorretorResumo, ResponsavelOut } from '../api/types';
import { App } from '../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const COMERCIAL_ME = {
  id: 'u-com-1',
  nome: 'Bruno Comercial',
  email: 'bruno@exemplo.test',
  papel: 'comercial' as const,
};

const ADMIN_ME = {
  id: 'u-adm-1',
  nome: 'Eva Administrativa',
  email: 'eva@exemplo.test',
  papel: 'administrativo' as const,
};

const RESPONSAVEIS: ResponsavelOut[] = [
  { id: 'u-com-1', nome: 'Bruno Comercial' },
  { id: 'u-com-2', nome: 'Carla Comercial' },
];

// Contagem do servidor (todas as páginas), não da página carregada.
const POR_ETAPA = { ativo: 5, prospecto: 17 };

const CORRETORES_LISTA: CorretorResumo[] = [
  {
    id: 'c-1',
    tipo: 'pf',
    nome: 'Lucas Fictício',
    documento: '***.982.247-**',
    susep: '20260001',
    etapa: 'ativo',
    responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
    atualizado_em: '2026-11-30T10:00:00Z',
  },
  {
    id: 'c-2',
    tipo: 'pj',
    nome: 'Horizonte Corretora Fictícia Ltda',
    documento: '11.***.***/0001-**',
    susep: null,
    etapa: 'prospecto',
    responsavel: { id: 'u-com-inativo', nome: 'Marcos Desativado', valido: false },
    atualizado_em: '2026-11-29T15:30:00Z',
  },
];

describe('CarteiraPage (/corretores)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('exibe estado vazio e oculta filtro de responsável para comercial', async () => {
    window.history.replaceState(null, '', '/corretores');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.includes('/corretores')) {
        return jsonResponse({ itens: [], total: 0, por_etapa: {} });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Nenhum corretor na sua carteira' },
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();
    expect(document.title).toBe('Carteira · CRM Schmid');
    expect(screen.getByRole('link', { name: 'Carteira' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(screen.queryByLabelText('Filtrar por responsável')).not.toBeInTheDocument();
    expect(
      fetchSpy.mock.calls.some(([input]) =>
        (typeof input === 'string' ? input : input.toString()).includes('/usuarios/responsaveis'),
      ),
    ).toBe(false);
  });

  it('lista corretores com documento mascarado, aviso de responsável inválido, chips com contagem, filtro de responsável e paginação para administrativo', async () => {
    window.history.replaceState(null, '', '/corretores');

    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);

      if (url.endsWith('/auth/me')) {
        return jsonResponse(ADMIN_ME);
      }
      if (url.endsWith('/usuarios/responsaveis')) {
        return jsonResponse(RESPONSAVEIS);
      }
      if (url.includes('/corretores')) {
        const parsed = new URL(url);
        const etapas = parsed.searchParams.getAll('etapa');
        const responsavelId = parsed.searchParams.get('responsavel_id');
        const pagina = Number(parsed.searchParams.get('pagina') ?? '1');

        if (etapas.includes('ativo')) {
          return jsonResponse({ itens: [CORRETORES_LISTA[0]!], total: 1, por_etapa: POR_ETAPA });
        }
        if (responsavelId === 'u-com-2') {
          return jsonResponse({ itens: [], total: 0, por_etapa: {} });
        }
        if (pagina === 2) {
          return jsonResponse({ itens: [CORRETORES_LISTA[1]!], total: 22, por_etapa: POR_ETAPA });
        }
        return jsonResponse({ itens: CORRETORES_LISTA, total: 22, por_etapa: POR_ETAPA });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByText('Lucas Fictício')).toBeInTheDocument();
    expect(screen.getByText('***.982.247-**')).toBeInTheDocument();
    expect(screen.getByText('11.***.***/0001-**')).toBeInTheDocument();
    expect(screen.getByText('20260001')).toBeInTheDocument();
    expect(screen.getByText('Responsável inválido')).toBeInTheDocument();

    // Chips de etapa com contagem
    const chipsGroup = screen.getByRole('group', { name: 'Filtrar por etapa' });
    const chipAtivo = within(chipsGroup).getByRole('button', { name: /^Ativo\b/i });
    expect(chipAtivo).toHaveTextContent('5');
    expect(within(chipsGroup).getByRole('button', { name: /Todas/i })).toHaveTextContent('22');
    expect(within(chipsGroup).getByRole('button', { name: /^Perdido\b/i })).toHaveTextContent('0');

    // Filtra por etapa Ativo
    fireEvent.click(chipAtivo);
    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes('etapa=ativo'))).toBe(true);
    });
    expect(screen.queryByText('Horizonte Corretora Fictícia Ltda')).not.toBeInTheDocument();

    // Volta para Todas e testa paginação
    fireEvent.click(within(chipsGroup).getByRole('button', { name: /Todas/i }));
    expect(await screen.findByText('Horizonte Corretora Fictícia Ltda')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Próxima' }));
    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes('pagina=2'))).toBe(true);
    });

    // Filtro por responsável (visível para administrativo)
    const respSelect = await screen.findByLabelText('Filtrar por responsável');
    await waitFor(() => {
      expect(within(respSelect).getByRole('option', { name: 'Carla Comercial' })).toBeInTheDocument();
    });
    fireEvent.change(respSelect, { target: { value: 'u-com-2' } });
    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes('responsavel_id=u-com-2'))).toBe(true);
    });
  });

  it('aplica máscara PF/PJ, valida documento no cliente e exibe mensagem da API em erro 409', async () => {
    window.history.replaceState(null, '', '/corretores');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.includes('/corretores') && method === 'GET') {
        return jsonResponse({ itens: [], total: 0, por_etapa: {} });
      }
      if (url.endsWith('/corretores') && method === 'POST') {
        return jsonResponse(
          { detail: 'Corretor já cadastrado, fale com o administrativo' },
          409,
        );
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Nenhum corretor na sua carteira' },
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();

    const novoBtn = screen.getAllByRole('button', { name: 'Novo corretor' })[0]!;
    fireEvent.click(novoBtn);

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).queryByLabelText('Responsável comercial')).not.toBeInTheDocument();

    // PF: máscara de CPF e campo Data de nascimento
    expect(within(dialog).getByLabelText('Data de nascimento')).toBeInTheDocument();
    expect(within(dialog).queryByLabelText('Nome fantasia')).not.toBeInTheDocument();

    const cpfInput = within(dialog).getByLabelText('CPF');
    fireEvent.change(cpfInput, { target: { value: '52998224725' } });
    expect(cpfInput).toHaveValue('529.982.247-25');

    // Valida CPF inválido no cliente (sem chamar POST)
    fireEvent.change(within(dialog).getByLabelText('Nome completo'), {
      target: { value: 'Pessoa Fictícia' },
    });
    fireEvent.change(cpfInput, { target: { value: '11111111111' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cadastrar corretor' }));
    expect(await within(dialog).findByText('CPF inválido.')).toBeInTheDocument();
    expect(
      fetchSpy.mock.calls.some(([, init]) => (init?.method ?? 'GET').toUpperCase() === 'POST'),
    ).toBe(false);

    // Alterna para PJ: campos mudam e máscara de CNPJ é aplicada
    fireEvent.click(within(dialog).getByLabelText('Pessoa Jurídica (CNPJ)'));
    expect(within(dialog).getByLabelText('Razão social')).toBeInTheDocument();
    expect(within(dialog).getByLabelText('Nome fantasia')).toBeInTheDocument();
    expect(within(dialog).queryByLabelText('Data de nascimento')).not.toBeInTheDocument();

    const cnpjInput = within(dialog).getByLabelText('CNPJ');
    fireEvent.change(cnpjInput, { target: { value: '11222333000181' } });
    expect(cnpjInput).toHaveValue('11.222.333/0001-81');

    // Submete e recebe 409 da API -> exibe mensagem exata da API
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cadastrar corretor' }));

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'Corretor já cadastrado, fale com o administrativo',
    );
  });

  it('exibe estado de erro e permite tentar novamente', async () => {
    window.history.replaceState(null, '', '/corretores');

    let tentativas = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.includes('/corretores')) {
        tentativas += 1;
        if (tentativas === 1) {
          return new Response(null, { status: 500 });
        }
        return jsonResponse({ itens: [CORRETORES_LISTA[0]!], total: 1, por_etapa: POR_ETAPA });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar a carteira de corretores.',
    );

    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByText('Lucas Fictício')).toBeInTheDocument();
  });
});
