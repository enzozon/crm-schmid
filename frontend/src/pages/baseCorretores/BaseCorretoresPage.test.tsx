import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SITUACAO_META } from '../../api/baseCorretores';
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
  { codigo: 'axa', nome: 'AXA', ordem: 5 },
  { codigo: 'youse', nome: 'Youse', ordem: 6 },
  { codigo: 'sompo', nome: 'Sompo', ordem: 7 },
  { codigo: 'metlife', nome: 'MetLife', ordem: 8 },
];

const ITENS_BASE = [
  {
    id: '11111111-1111-4111-8111-111111111111',
    razao_social: 'ALPHA CORRETORA DE SEGUROS LTDA',
    nome_fantasia: 'Alpha Seguros',
    documento: '11444777000161',
    susep: '202012345',
    cidade: 'Vitória',
    uf: 'ES',
    susep_alerta: null,
    vinculos: {
      bradesco: { estado: 'confirmado', fonte: 'portal', texto_planilha: null, situacao: 'cadastrado' },
      suhai: { estado: 'so_planilha', fonte: null, texto_planilha: 'em_processo', situacao: 'em_processo' },
      mapfre: { estado: 'so_planilha', fonte: null, texto_planilha: 'nao_tem_interesse', situacao: 'nao_tem_interesse' },
      zurich: { estado: 'so_planilha', fonte: null, texto_planilha: 'filial', situacao: 'filial' },
      axa: { estado: 'outra_assessoria', fonte: null, texto_planilha: 'outra_assessoria', situacao: 'outra_assessoria' },
      youse: { estado: 'sem_cadastro', fonte: null, texto_planilha: 'sem_cadastro', situacao: 'sem_cadastro' },
      sompo: { estado: 'so_planilha', fonte: null, texto_planilha: 'nao_aprovado', situacao: 'nao_aprovado' },
      metlife: { estado: 'so_planilha', fonte: null, texto_planilha: 'produtor', situacao: 'produtor' },
    },
  },
  {
    id: '22222222-2222-4222-8222-222222222222',
    razao_social: 'BETA ADMINISTRADORA E CORRETORA LTDA',
    nome_fantasia: null,
    documento: null,
    susep: null,
    cidade: 'Vila Velha',
    uf: 'ES',
    susep_alerta: 'suspensa',
    vinculos: {
      bradesco: { estado: 'sem_cadastro', fonte: null, texto_planilha: null, situacao: null },
    },
  },
  {
    id: '33333333-3333-4333-8333-333333333333',
    razao_social: 'GAMA CONSULTORIA DE SEGUROS LTDA',
    nome_fantasia: 'Gama',
    documento: '11222333000181',
    susep: '202099999',
    cidade: 'Serra',
    uf: 'ES',
    susep_alerta: 'nao_encontrada',
    vinculos: {
      mapfre: { estado: 'so_planilha', fonte: null, texto_planilha: 'cadastrado', situacao: 'cadastrado' },
    },
  },
];

const CONTAGEM_BASE = {
  em_processo: 1,
  cadastrado: 2,
  nao_tem_interesse: 1,
  filial: 1,
  outra_assessoria: 1,
  sem_cadastro: 1,
  nao_aprovado: 1,
  produtor: 1,
  vazio: 2,
};

describe('BaseCorretoresPage (/base-corretores)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renderiza colunas fixas (corretora, CNPJ formatado, cidade, SUSEP), chips com cores exatas e célula vazia para null', async () => {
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
        return jsonResponse({
          itens: ITENS_BASE,
          total: 3,
          contagem_situacao: CONTAGEM_BASE,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Base de Corretores' }),
    ).toBeInTheDocument();
    expect(await screen.findByText(/corretoras/i)).toHaveTextContent('3 corretoras');

    // Cabeçalhos das colunas fixas + seguradoras
    expect(screen.getByRole('columnheader', { name: 'Corretora' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'CNPJ' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Cidade' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'SUSEP' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: /Bradesco/i })).toBeInTheDocument();

    // Linha Alpha: razão social, fantasia, CNPJ formatado, cidade, SUSEP e os 8 chips com cores exatas
    const alphaRow = screen
      .getByRole('link', { name: 'ALPHA CORRETORA DE SEGUROS LTDA' })
      .closest('tr')!;
    expect(within(alphaRow).getByText('Alpha Seguros')).toBeInTheDocument();
    expect(within(alphaRow).getByText('11.444.777/0001-61')).toBeInTheDocument();
    expect(within(alphaRow).getByText('Vitória/ES')).toBeInTheDocument();
    expect(within(alphaRow).getByText('202012345')).toBeInTheDocument();
    expect(within(alphaRow).queryByText('Sem SUSEP')).not.toBeInTheDocument();

    const esperado: Array<[string, string, string]> = [
      ['Cadastrado', 'rgb(17, 115, 75)', 'rgb(255, 255, 255)'],
      ['Em processo', 'rgb(255, 229, 160)', 'rgb(71, 56, 34)'],
      ['Não tem interesse', 'rgb(177, 2, 2)', 'rgb(255, 255, 255)'],
      ['Filial', 'rgb(10, 83, 168)', 'rgb(255, 255, 255)'],
      ['Outra Assessoria', 'rgb(71, 56, 34)', 'rgb(255, 229, 160)'],
      ['Sem cadastro', 'rgb(255, 207, 201)', 'rgb(177, 2, 2)'],
      ['Não aprovado', 'rgb(61, 61, 61)', 'rgb(255, 255, 255)'],
      ['Produtor', 'rgb(90, 50, 134)', 'rgb(255, 255, 255)'],
    ];
    for (const [label, bg, fg] of esperado) {
      const chip = within(alphaRow).getByText(label);
      expect(chip).toHaveClass('base-chip-pill');
      expect(chip).toHaveStyle({ backgroundColor: bg, color: fg });
    }

    // "Em transferencia" não existe na planilha (decisão do Enzo)
    expect(SITUACAO_META).not.toHaveProperty('em_transferencia');

    // Linha Beta: células null ficam vazias + selo Sem SUSEP com tooltip "suspensa"
    const betaRow = screen
      .getByRole('link', { name: 'BETA ADMINISTRADORA E CORRETORA LTDA' })
      .closest('tr')!;
    const seloSuspensa = within(betaRow).getByText('Sem SUSEP');
    expect(seloSuspensa).toHaveAttribute('title', expect.stringMatching(/suspensa/i));
    const betaSegCells = betaRow.querySelectorAll('td.base-seg-td');
    expect(betaSegCells.length).toBe(SEGURADORAS.length);
    for (const cell of betaSegCells) {
      expect(cell).toBeEmptyDOMElement();
    }

    // Linha Gama: selo Sem SUSEP com tooltip "não encontrada"
    const gamaRow = screen
      .getByRole('link', { name: 'GAMA CONSULTORIA DE SEGUROS LTDA' })
      .closest('tr')!;
    expect(within(gamaRow).getByText('Sem SUSEP')).toHaveAttribute(
      'title',
      expect.stringMatching(/não encontrada/i),
    );
  });

  it('aplica filtro múltiplo de situação em chips com contador (incluindo Sem informação), seguradora e busca', async () => {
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
        return jsonResponse({
          itens: [ITENS_BASE[0]],
          total: 1,
          contagem_situacao: CONTAGEM_BASE,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('link', { name: 'ALPHA CORRETORA DE SEGUROS LTDA' }),
    ).toBeInTheDocument();

    const sitGroup = screen.getByRole('group', { name: 'Filtrar por situação' });
    const chipCadastrado = within(sitGroup).getByRole('button', { name: /Cadastrado/i });
    const chipEmProcesso = within(sitGroup).getByRole('button', { name: /Em processo/i });
    const chipSemInfo = within(sitGroup).getByRole('button', { name: /Sem informação/i });

    expect(chipCadastrado).toHaveTextContent('Cadastrado2');
    expect(chipSemInfo).toHaveTextContent('Sem informação2');

    // Seleção múltipla: Cadastrado + Em processo + Sem informação
    fireEvent.click(chipCadastrado);
    fireEvent.click(chipEmProcesso);
    fireEvent.click(chipSemInfo);

    expect(chipCadastrado).toHaveAttribute('aria-pressed', 'true');
    expect(chipEmProcesso).toHaveAttribute('aria-pressed', 'true');
    expect(chipSemInfo).toHaveAttribute('aria-pressed', 'true');

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(
          /\/base-corretores\?.*situacao=cadastrado&situacao=em_processo&situacao=vazio/,
        ),
        expect.anything(),
      );
    });

    // Filtro de seguradora
    const segSelect = screen.getByLabelText('Filtrar por seguradora');
    fireEvent.change(segSelect, { target: { value: 'bradesco' } });

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(/\/base-corretores\?.*seguradora=bradesco/),
        expect.anything(),
      );
    });
    expect(within(sitGroup).getByText('Situação na Bradesco:')).toBeInTheDocument();

    // Busca por SUSEP / CNPJ / nome
    const searchInput = screen.getByLabelText('Buscar por nome, CNPJ ou SUSEP');
    fireEvent.change(searchInput, { target: { value: '202012345' } });
    fireEvent.submit(searchInput.closest('form')!);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(/\/base-corretores\?.*busca=202012345/),
        expect.anything(),
      );
    });

    // Limpar filtros remove seleção dos chips e busca
    fireEvent.click(screen.getByRole('button', { name: 'Limpar filtros' }));
    expect(chipCadastrado).toHaveAttribute('aria-pressed', 'false');
    expect(chipEmProcesso).toHaveAttribute('aria-pressed', 'false');
    expect(chipSemInfo).toHaveAttribute('aria-pressed', 'false');
  });

  it('clique na linha navega para /corretores/:id com origem da base e botão Voltar à base', async () => {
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
      if (url.endsWith('/base-corretores/11111111-1111-4111-8111-111111111111')) {
        return jsonResponse({
          id: '11111111-1111-4111-8111-111111111111',
          situacoes: [{ seguradora: 'bradesco', situacao: 'cadastrado', fonte: 'portal' }],
          contatos: [],
          ultima_visita: null,
          intervalo_visita_dias: null,
          proxima_visita: null,
        });
      }
      if (url.includes('/base-corretores')) {
        return jsonResponse({
          itens: [ITENS_BASE[0]],
          total: 1,
          contagem_situacao: CONTAGEM_BASE,
        });
      }
      if (url.endsWith('/corretores/11111111-1111-4111-8111-111111111111')) {
        return jsonResponse({
          id: '11111111-1111-4111-8111-111111111111',
          tipo: 'pj',
          nome: 'ALPHA CORRETORA DE SEGUROS LTDA',
          nome_fantasia: 'Alpha Seguros',
          documento: '11444777000161',
          susep: '202012345',
          nascimento: null,
          email: 'alpha@exemplo.test',
          telefone: null,
          whatsapp: null,
          cep: null,
          logradouro: null,
          numero: null,
          complemento: null,
          bairro: null,
          cidade: 'Vitória',
          uf: 'ES',
          etapa: 'ativo',
          responsavel: { id: 'u-1', nome: 'Ana Comercial', valido: true },
          fim_parceria_em: null,
          anonimizado_em: null,
          criado_em: '2026-11-01T10:00:00Z',
          atualizado_em: '2026-11-30T10:00:00Z',
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const alphaRow = (
      await screen.findByRole('link', { name: 'ALPHA CORRETORA DE SEGUROS LTDA' })
    ).closest('tr')!;
    fireEvent.click(within(alphaRow).getByText('Vitória/ES'));

    await waitFor(() => {
      expect(window.location.pathname).toBe('/corretores/11111111-1111-4111-8111-111111111111');
    });

    const voltarBase = await screen.findByRole('link', { name: 'Voltar à base' });
    expect(voltarBase).toHaveAttribute('href', '/base-corretores');
    expect(
      await screen.findByRole('heading', { name: 'Situação nas seguradoras' }),
    ).toBeInTheDocument();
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
          termo_pendente: false,
        });
      }
      if (url.endsWith('/portal/referencias')) {
        return jsonResponse({ seguradoras: [] });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/portal');
    });
    expect(await screen.findByRole('heading', { name: 'Minha produção' })).toBeInTheDocument();
    expect(
      await screen.findByText('Sua produção ainda não foi carregada'),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'Base de Corretores' }),
    ).not.toBeInTheDocument();
  });

  it('exibe botão Nova corretora e exporta Excel com os filtros atuais (busca, seguradora, situação)', async () => {
    window.history.replaceState(null, '', '/base-corretores');

    const createObjectUrlSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:base-export-teste');
    const revokeObjectUrlSpy = vi
      .spyOn(URL, 'revokeObjectURL')
      .mockImplementation(() => undefined);
    const anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);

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
      if (url.includes('/base-corretores/exportar.xlsx')) {
        return new Response(new Uint8Array([80, 75, 3, 4]), {
          status: 200,
          headers: {
            'Content-Type':
              'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'Content-Disposition': 'attachment; filename="base-digital-2026-12-02.xlsx"',
          },
        });
      }
      if (url.includes('/base-corretores')) {
        return jsonResponse({
          itens: [ITENS_BASE[0]],
          total: 1,
          contagem_situacao: CONTAGEM_BASE,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('link', { name: 'ALPHA CORRETORA DE SEGUROS LTDA' }),
    ).toBeInTheDocument();

    const novaBtn = screen.getByRole('link', { name: 'Nova corretora' });
    expect(novaBtn).toHaveAttribute('href', '/base-corretores/nova');

    // Aplica busca, seguradora e situação
    const searchInput = screen.getByLabelText('Buscar por nome, CNPJ ou SUSEP');
    fireEvent.change(searchInput, { target: { value: 'Alpha' } });
    fireEvent.submit(searchInput.closest('form')!);

    fireEvent.change(screen.getByLabelText('Filtrar por seguradora'), {
      target: { value: 'bradesco' },
    });

    const sitGroup = screen.getByRole('group', { name: 'Filtrar por situação' });
    fireEvent.click(within(sitGroup).getByRole('button', { name: /Cadastrado/i }));

    // Clica em Exportar Excel
    fireEvent.click(screen.getByRole('button', { name: 'Exportar Excel' }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringMatching(
          /\/base-corretores\/exportar\.xlsx\?busca=Alpha&seguradora=bradesco&situacao=cadastrado/,
        ),
        expect.objectContaining({ method: 'GET', credentials: 'include' }),
      );
    });

    expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    expect(anchorClickSpy).toHaveBeenCalledTimes(1);
    expect(revokeObjectUrlSpy).not.toThrow();
  });

  it('em erro de carregamento, não exibe "Nenhuma corretora encontrada" e permite tentar novamente', async () => {
    window.history.replaceState(null, '', '/base-corretores');

    let falhar = true;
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
        if (falhar) {
          return jsonResponse({ detail: 'erro' }, 500);
        }
        return jsonResponse({
          itens: [ITENS_BASE[0]],
          total: 1,
          contagem_situacao: CONTAGEM_BASE,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const alerta = await screen.findByRole('alert');
    expect(alerta).toHaveTextContent('Não foi possível carregar a base de corretores.');
    expect(screen.queryByText('Nenhuma corretora encontrada')).not.toBeInTheDocument();
    expect(screen.queryByText('Ainda não há corretoras carregadas na base.')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Sem informação/ })).toHaveTextContent('—');

    falhar = false;
    fireEvent.click(within(alerta).getByRole('button', { name: 'Tentar novamente' }));

    expect(
      await screen.findByRole('link', { name: 'ALPHA CORRETORA DE SEGUROS LTDA' }),
    ).toBeInTheDocument();
  });

  it('mantém colunas CNPJ, Cidade e SUSEP depois das seguradoras e exibe pendências só para gestor', async () => {
    window.history.replaceState(null, '', '/base-corretores');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-g',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
        });
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.includes('/base-corretores/revisao')) {
        return jsonResponse({ abas: { match_nome: 5 }, itens: [], total: 5 });
      }
      if (url.includes('/base-corretores/inativacoes')) {
        return jsonResponse([{ id: '1' }, { id: '2' }]);
      }
      if (url.includes('/base-corretores')) {
        return jsonResponse({
          itens: [ITENS_BASE[0]],
          total: 1,
          contagem_situacao: CONTAGEM_BASE,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('link', { name: 'ALPHA CORRETORA DE SEGUROS LTDA' }),
    ).toBeInTheDocument();

    const cabecalhos = screen.getAllByRole('columnheader').map((th) => th.textContent?.trim());
    expect(cabecalhos).toEqual([
      'Corretora',
      ...SEGURADORAS.map((s) => s.nome),
      'CNPJ',
      'Cidade',
      'SUSEP',
    ]);

    const decisoes = await screen.findByRole('region', { name: 'Esperando decisão' });
    expect(within(decisoes).getByText('5 itens na fila de revisão')).toBeInTheDocument();
    expect(within(decisoes).getByText('2 pedidos de inativação')).toBeInTheDocument();
    expect(within(decisoes).getByRole('link', { name: 'Revisar a fila' })).toHaveAttribute(
      'href',
      '/base-corretores/revisao',
    );
    expect(within(decisoes).getByRole('link', { name: 'Ver pedidos' })).toHaveAttribute(
      'href',
      '/base-corretores/inativacoes',
    );

    const btnFiltroMovel = screen.getByRole('button', { name: /Filtrar por situação/i });
    expect(btnFiltroMovel).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(btnFiltroMovel);
    expect(btnFiltroMovel).toHaveAttribute('aria-expanded', 'true');
  });
});
