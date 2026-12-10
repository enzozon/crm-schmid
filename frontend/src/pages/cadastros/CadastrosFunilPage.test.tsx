import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

// Só dados fictícios (spec 020, T20-6).
const LEAD_ID = 'eeeeeeee-0000-4000-8000-000000000001';
const GESTORA = { id: 'u-1', nome: 'Gestora Teste' };
const ADMIN = { id: 'u-3', nome: 'Admin Teste' };

type Papel = 'gestor' | 'administrativo' | 'comercial';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const etapa = (n: number, entrou: number, concluiu: number) => ({
  etapa: n,
  entrou,
  concluiu,
  saiu: Math.max(0, entrou - concluiu),
  taxa_conclusao: entrou ? Math.min(100, (concluiu * 100) / entrou) : null,
  segundos_medio: concluiu ? 45 : null,
  faixas: [concluiu, 0, 0, 0, 0],
  ultimos_campos: n === 1 ? [{ campo: 'email', total: 3 }] : [],
});

const item = {
  id: LEAD_ID,
  cnpj: '11444777000161',
  razao_social: 'Corretora Fictícia de Teste',
  contato_nome: 'Fulana de Teste',
  telefone: '(27) 90000-0000',
  whatsapp: null,
  email: 'contato@exemplo.test',
  etapa_concluida: 2,
  status: 'a_ligar',
  responsavel: null,
  tentativas: 2,
  convertido: false,
  retomado_em: '2026-12-08T12:00:00Z',
  expira_em_dias: 88,
};

const lead = {
  ...item,
  observacao: 'Ligar à tarde',
  dados: { seguradoras: ['excelsior'] },
  pedido_id: null,
  historico: [{ tipo: 'retomada', autor: null, de: null, para: '2', criado_em: '2026-12-08T12:00:00Z' }],
};

type Opcoes = {
  papel: Papel;
  funil?: () => Response;
  leads?: () => Response;
  patch?: (corpo: unknown) => Response;
  link?: () => Response;
};

function mockApi({ papel, funil, leads, patch, link }: Opcoes) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = init?.method ?? 'GET';
    if (url.endsWith('/auth/me')) return json({ ...GESTORA, email: 'gestora@exemplo.test', papel });
    if (url.includes('/cadastros/funil?')) {
      if (papel === 'comercial') return json({ detail: 'proibido' }, 403);
      return funil ? funil() : json({
        etapas: [etapa(1, 10, 6), etapa(2, 6, 5), etapa(3, 5, 3), etapa(4, 3, 3), etapa(5, 3, 2)],
        leads: { total: 1, por_status: { a_ligar: 1 } },
      });
    }
    if (url.includes('/cadastros/leads?')) return leads ? leads() : json({ itens: [item], total: 1 });
    if (url.endsWith(`/cadastros/leads/${LEAD_ID}/link`) && method === 'POST') {
      return link ? link() : json({ link: 'https://portal.exemplo/cadastro/continuar#token-ficticio', expira_em: '2026-12-17T12:00:00Z' }, 201);
    }
    if (url.endsWith(`/cadastros/leads/${LEAD_ID}`) && method === 'PATCH') {
      return patch ? patch(JSON.parse(String(init?.body))) : json(lead);
    }
    if (url.endsWith(`/cadastros/leads/${LEAD_ID}`)) return json(lead);
    if (url.endsWith('/usuarios')) {
      return json([
        { ...GESTORA, email: 'g@exemplo.test', papel: 'gestor', ativo: true, pendente: false, corretor_id: null, corretor_nome: null },
        { ...ADMIN, email: 'a@exemplo.test', papel: 'administrativo', ativo: true, pendente: false, corretor_id: null, corretor_nome: null },
        { id: 'u-2', nome: 'Comercial Teste', email: 'c@exemplo.test', papel: 'comercial', ativo: true, pendente: false, corretor_id: null, corretor_nome: null },
      ]);
    }
    return new Response(null, { status: 404 });
  });
}

function abrir(caminho: string, opcoes: Opcoes) {
  window.history.replaceState(null, '', caminho);
  const spy = mockApi(opcoes);
  render(<App />);
  return spy;
}

describe('Cadastros — aba Funil (spec 020)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('comercial não vê a aba Funil e a URL direta mostra sem acesso, sem chamar a API do funil', async () => {
    const spy = abrir('/cadastros/funil', { papel: 'comercial' });
    expect(await screen.findByText('Você não tem acesso a esta área.')).toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).includes('/cadastros/funil'))).toBe(false);
    expect(spy.mock.calls.some(([u]) => String(u).includes('/cadastros/leads'))).toBe(false);
  });

  it('gestor vê a aba na subnavegação, as métricas por etapa e a lista de leads', async () => {
    abrir('/cadastros/funil', { papel: 'gestor' });
    const nav = await screen.findByRole('navigation', { name: 'Navegação de Cadastros' });
    expect(within(nav).getByRole('link', { name: /Funil/ })).toHaveAttribute('aria-current', 'page');
    const funil = await screen.findByRole('region', { name: 'Funil por etapa' });
    expect(within(funil).getByText('1. CNPJ e contato')).toBeInTheDocument();
    expect(within(funil).getByText('10 → 6')).toBeInTheDocument();
    expect(within(funil).getAllByText('60%')).toHaveLength(2); // etapas 1 (6/10) e 3 (3/5)
    expect(within(funil).getByText('E-mail (3)')).toBeInTheDocument();
    const tabela = await screen.findByRole('table');
    expect(within(tabela).getByText(/2 tentativas/)).toBeInTheDocument();
    expect(within(tabela).getByText('2. Seguradoras')).toBeInTheDocument();
    expect(within(tabela).getByText('vence em 88 dias')).toBeInTheDocument();
  });

  it('ficha: gera o link uma vez só, com o aviso de que o anterior deixa de valer', async () => {
    const spy = abrir('/cadastros/funil', { papel: 'administrativo' });
    fireEvent.click(await screen.findByRole('button', { name: 'Corretora Fictícia de Teste' }));
    const ficha = await screen.findByRole('dialog');
    expect(await within(ficha).findByText('Fulana de Teste')).toBeInTheDocument();
    expect(within(ficha).getByRole('button', { name: 'Copiar E-mail' })).toBeInTheDocument();

    fireEvent.click(within(ficha).getByRole('button', { name: /Gerar link continuar/ }));
    expect(within(ficha).getByText(/o anterior .* deixar de valer/)).toBeInTheDocument();
    fireEvent.click(within(ficha).getByRole('button', { name: 'Gerar link' }));
    const campo = await within(ficha).findByRole('textbox', { name: 'Link continuar cadastro' });
    expect(campo).toHaveValue('https://portal.exemplo/cadastro/continuar#token-ficticio');
    expect(within(ficha).getByText(/o link aparece só esta vez/)).toBeInTheDocument();
    expect(spy.mock.calls.filter(([u, i]) => String(u).endsWith('/link') && i?.method === 'POST')).toHaveLength(1);

    // reabrir a ficha não mostra o link de novo
    fireEvent.click(within(ficha).getByRole('button', { name: /Fechar/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Corretora Fictícia de Teste' }));
    const ficha2 = await screen.findByRole('dialog');
    await within(ficha2).findByText('Fulana de Teste');
    expect(within(ficha2).queryByRole('textbox', { name: 'Link continuar cadastro' })).toBeNull();
  });

  it('ficha: PATCH manda só o que mudou e null para desatribuir e apagar a observação', async () => {
    const corpos: unknown[] = [];
    abrir('/cadastros/funil', {
      papel: 'gestor',
      patch: (corpo) => {
        corpos.push(corpo);
        return json({ ...lead, status: 'liguei', observacao: null });
      },
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Corretora Fictícia de Teste' }));
    const ficha = await screen.findByRole('dialog');
    await within(ficha).findByText('Fulana de Teste');
    await waitFor(() => expect(within(ficha).getByRole('option', { name: 'Admin Teste' })).toBeInTheDocument());
    expect(within(ficha).queryByRole('option', { name: 'Comercial Teste' })).toBeNull();
    fireEvent.change(within(ficha).getByLabelText('Status'), { target: { value: 'liguei' } });
    fireEvent.change(within(ficha).getByLabelText('Observação'), { target: { value: '' } });
    fireEvent.click(within(ficha).getByRole('button', { name: 'Salvar' }));
    await within(ficha).findByText('Alterações salvas.');
    expect(corpos).toEqual([{ status: 'liguei', observacao: null }]);
  });

  it('estados vazio e erro com tentar novamente', async () => {
    let falhar = true;
    abrir('/cadastros/funil', {
      papel: 'gestor',
      funil: () => (falhar ? json({}, 500) : json({ etapas: [etapa(1, 0, 0)], leads: { total: 0, por_status: {} } })),
      leads: () => json({ itens: [], total: 0 }),
    });
    expect(await screen.findByText('Não foi possível carregar o funil.')).toBeInTheDocument();
    expect(await screen.findByText('Nenhum lead encontrado.')).toBeInTheDocument();
    falhar = false;
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByText('Nenhum acesso ao cadastro no período.')).toBeInTheDocument();
  });
});
