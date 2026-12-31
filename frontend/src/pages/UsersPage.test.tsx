import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { UsuarioItem } from '../api/types';
import { App } from '../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const GESTOR_ME = {
  id: 'u-gestor',
  nome: 'Ana Gestora',
  email: 'ana@exemplo.test',
  papel: 'gestor' as const,
};

const INITIAL_USERS: UsuarioItem[] = [
  {
    id: 'u-gestor',
    nome: 'Ana Gestora',
    email: 'ana@exemplo.test',
    papel: 'gestor',
    ativo: true,
    pendente: false,
  },
  {
    id: 'u-pendente',
    nome: 'Diego Pendente',
    email: 'diego@exemplo.test',
    papel: 'comercial',
    ativo: true,
    pendente: true,
  },
  {
    id: 'u-ativo',
    nome: 'Eva Administrativa',
    email: 'eva@exemplo.test',
    papel: 'administrativo',
    ativo: true,
    pendente: false,
  },
  {
    id: 'u-inativo',
    nome: 'Fábio Inativo',
    email: 'fabio@exemplo.test',
    papel: 'comercial',
    ativo: false,
    pendente: false,
  },
];

describe('UsersPage (/usuarios)', () => {
  it('mostra conta histórica do legado com selo e sem ações', async () => {
    window.history.replaceState(null, '', '/usuarios');
    const historica: UsuarioItem = {
      id: 'u-historica',
      nome: 'Suporte Metas (legado)',
      email: 'thiago@legado.invalid',
      papel: 'comercial',
      ativo: false,
      pendente: true,
    };
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/usuarios')) return jsonResponse([...INITIAL_USERS, historica]);
      return jsonResponse([]);
    });

    render(<App />);

    const celula = await screen.findByText('thiago@legado.invalid');
    const linha = celula.closest('tr') as HTMLElement;
    expect(within(linha).getByText('Histórica (legado)')).toBeInTheDocument();
    expect(within(linha).queryByRole('button')).not.toBeInTheDocument();
    expect(within(linha).queryByRole('combobox')).not.toBeInTheDocument();
    const outra = screen.getByText('fabio@exemplo.test').closest('tr') as HTMLElement;
    expect(within(outra).getByRole('button', { name: 'Reativar' })).toBeInTheDocument();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('bloqueia acesso para usuário não gestor', async () => {
    window.history.replaceState(null, '', '/usuarios');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-com',
          nome: 'Bruno Comercial',
          email: 'bruno@exemplo.test',
          papel: 'comercial',
        });
      }
      return new Response(null, { status: 403 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Usuários' })).not.toBeInTheDocument();
  });

  it('lista usuários, convida em <dialog> com copiar link, reemite, redefine, troca papel e desativa', async () => {
    window.history.replaceState(null, '', '/usuarios');

    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    let usersDb = [...INITIAL_USERS];

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/usuarios') && method === 'GET') {
        return jsonResponse(usersDb);
      }
      if (url.endsWith('/usuarios/convites') && method === 'POST') {
        const novo: UsuarioItem = {
          id: 'u-novo',
          nome: 'Gabriela Nova',
          email: 'gabriela@exemplo.test',
          papel: 'comercial',
          ativo: true,
          pendente: true,
        };
        usersDb = [...usersDb, novo];
        return jsonResponse(
          {
            usuario_id: novo.id,
            link: 'http://localhost:5173/convite#t=novo-token-123',
            expira_em: '2026-11-30T14:50:00Z',
          },
          201,
        );
      }
      if (url.endsWith('/usuarios/u-pendente/convite') && method === 'POST') {
        return jsonResponse(
          {
            link: 'http://localhost:5173/convite#t=reemitido-456',
            expira_em: '2026-11-30T15:00:00Z',
          },
          201,
        );
      }
      if (url.endsWith('/usuarios/u-ativo/redefinir-acesso') && method === 'POST') {
        usersDb = usersDb.map((item) =>
          item.id === 'u-ativo' ? { ...item, pendente: true } : item,
        );
        return jsonResponse(
          {
            link: 'http://localhost:5173/convite#t=redefinido-789',
            expira_em: '2026-11-30T15:10:00Z',
          },
          201,
        );
      }
      if (url.endsWith('/usuarios/u-gestor') && method === 'PATCH') {
        return jsonResponse({ detail: 'Deve existir ao menos um gestor ativo.' }, 409);
      }
      if (url.endsWith('/usuarios/u-inativo') && method === 'PATCH') {
        usersDb = usersDb.map((item) =>
          item.id === 'u-inativo' ? { ...item, ativo: true } : item,
        );
        return jsonResponse({ ...INITIAL_USERS[3], ativo: true }, 200);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Usuários' })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe('Usuários · CRM Schmid'));
    expect(await screen.findByText('Diego Pendente')).toBeInTheDocument();
    expect(screen.getByText('Eva Administrativa')).toBeInTheDocument();
    expect(screen.getByText('Fábio Inativo')).toBeInTheDocument();

    // 1) Convidar usuário em <dialog> nativo
    const inviteTrigger = screen.getByRole('button', { name: 'Convidar usuário' });
    inviteTrigger.focus();
    fireEvent.click(inviteTrigger);

    const dialog = screen.getByRole('dialog');
    expect(dialog.tagName).toBe('DIALOG');

    fireEvent.change(within(dialog).getByLabelText('Nome completo'), {
      target: { value: 'Gabriela Nova' },
    });
    fireEvent.change(within(dialog).getByLabelText('E-mail'), {
      target: { value: 'gabriela@exemplo.test' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gerar convite' }));

    const linkInput = await within(dialog).findByLabelText('Link do convite');
    expect(linkInput).toHaveValue('http://localhost:5173/convite#t=novo-token-123');

    fireEvent.click(within(dialog).getByRole('button', { name: 'Copiar' }));
    await waitFor(() => {
      expect(writeTextMock).toHaveBeenCalledWith(
        'http://localhost:5173/convite#t=novo-token-123',
      );
    });

    fireEvent.click(within(dialog).getByRole('button', { name: 'Concluir' }));
    expect(document.activeElement).toBe(inviteTrigger);

    // 2) Reemitir convite (pendente) com confirmação
    const diegoRow = screen.getByText('Diego Pendente').closest('tr');
    expect(diegoRow).not.toBeNull();
    fireEvent.click(within(diegoRow!).getByRole('button', { name: 'Reemitir convite' }));

    const reissueDialog = screen.getByRole('dialog');
    fireEvent.click(within(reissueDialog).getByRole('button', { name: 'Confirmar reemissão' }));
    expect(await within(reissueDialog).findByLabelText('Link do convite')).toHaveValue(
      'http://localhost:5173/convite#t=reemitido-456',
    );
    fireEvent.click(within(reissueDialog).getByRole('button', { name: 'Fechar' }));

    // 3) Redefinir acesso (ativo) com confirmação
    const evaRow = screen.getByText('Eva Administrativa').closest('tr');
    expect(evaRow).not.toBeNull();
    fireEvent.click(within(evaRow!).getByRole('button', { name: 'Redefinir acesso' }));

    const resetDialog = screen.getByRole('dialog');
    fireEvent.click(within(resetDialog).getByRole('button', { name: 'Confirmar redefinição' }));
    expect(await within(resetDialog).findByLabelText('Link do convite')).toHaveValue(
      'http://localhost:5173/convite#t=redefinido-789',
    );
    fireEvent.click(within(resetDialog).getByRole('button', { name: 'Fechar' }));

    // 4) Trocar papel do último gestor → 409 com alerta
    const gestorRoleSelect = screen.getByLabelText('Papel de Ana Gestora');
    fireEvent.change(gestorRoleSelect, { target: { value: 'comercial' } });
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Deve existir ao menos um gestor ativo.',
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/usuarios/u-gestor',
      expect.objectContaining({
        method: 'PATCH',
        credentials: 'include',
        headers: expect.objectContaining({ 'X-Requested-With': 'crm' }),
      }),
    );

    // 5) Desativar último gestor → 409 exibido no diálogo de confirmação
    const gestorRow = within(screen.getByRole('table')).getByText('Ana Gestora').closest('tr');
    expect(gestorRow).not.toBeNull();
    fireEvent.click(within(gestorRow!).getByRole('button', { name: 'Desativar' }));

    const deactivateDialog = screen.getByRole('dialog');
    fireEvent.click(
      within(deactivateDialog).getByRole('button', { name: 'Confirmar desativação' }),
    );
    expect(await within(deactivateDialog).findByRole('alert')).toHaveTextContent(
      'Deve existir ao menos um gestor ativo.',
    );
    fireEvent.click(within(deactivateDialog).getByRole('button', { name: 'Cancelar' }));

    // 6) Reativar usuário inativo com confirmação
    fireEvent.change(screen.getByLabelText('Buscar usuário'), { target: { value: 'Fábio' } });
    fireEvent.change(screen.getByLabelText('Filtrar por estado'), { target: { value: 'inativo' } });
    const fabioRow = screen.getByText('Fábio Inativo').closest('tr');
    expect(fabioRow).not.toBeNull();
    fireEvent.click(within(fabioRow!).getByRole('button', { name: 'Reativar' }));

    const reactivateDialog = screen.getByRole('dialog');
    fireEvent.click(
      within(reactivateDialog).getByRole('button', { name: 'Confirmar reativação' }),
    );

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/usuarios/u-inativo',
        expect.objectContaining({
          method: 'PATCH',
          credentials: 'include',
          headers: expect.objectContaining({ 'X-Requested-With': 'crm' }),
          body: JSON.stringify({ ativo: true }),
        }),
      );
    });
  });

  it('convida corretor externo, mostra corretor vinculado sem seletor de papel e trata 409 email_indisponivel e 422 limite do piloto', async () => {
    window.history.replaceState(null, '', '/usuarios');

    let usersDb: UsuarioItem[] = [
      ...INITIAL_USERS,
      {
        id: 'u-corr-1',
        nome: 'Helena Corretora',
        email: 'helena@corretora.exemplo.test',
        papel: 'corretor',
        ativo: true,
        pendente: false,
        corretor_id: 'c-1',
        corretor_nome: 'Corretora Horizonte Ltda',
      },
    ];
    let modoErro: 'none' | 'email_indisponivel' | 'limite' = 'none';

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/usuarios') && method === 'GET') {
        return jsonResponse(usersDb);
      }
      if (url.includes('/corretores') && method === 'GET') {
        return jsonResponse({
          total: 2,
          por_etapa: { ativo: 2 },
          itens: [
            {
              id: 'c-1',
              nome: 'Corretora Horizonte Ltda',
              tipo: 'pj',
              etapa: 'ativo',
              documento_mascarado: '12.***/0001-90',
              responsavel: null,
            },
            {
              id: 'c-2',
              nome: 'Corretora Pinheiros Ltda',
              tipo: 'pj',
              etapa: 'ativo',
              documento_mascarado: '98.***/0001-10',
              responsavel: null,
            },
          ],
        });
      }
      if (url.endsWith('/usuarios/convites-corretor') && method === 'POST') {
        if (modoErro === 'email_indisponivel') {
          return jsonResponse({ detail: 'email_indisponivel' }, 409);
        }
        if (modoErro === 'limite') {
          return jsonResponse({ detail: 'limite do piloto sem 2FA' }, 422);
        }
        usersDb = [
          ...usersDb,
          {
            id: 'u-corr-2',
            nome: 'Igor Pinheiros',
            email: 'igor@pinheiros.exemplo.test',
            papel: 'corretor',
            ativo: true,
            pendente: true,
            corretor_id: 'c-2',
            corretor_nome: 'Corretora Pinheiros Ltda',
          },
        ];
        return jsonResponse(
          {
            usuario_id: 'u-corr-2',
            link: 'http://localhost:5173/convite#t=token-corretor-123',
            expira_em: '2026-12-04T12:00:00Z',
          },
          201,
        );
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    // Corretor existente aparece com nome vinculado e sem seletor de papel interno
    expect(await screen.findByText('Helena Corretora')).toBeInTheDocument();
    expect(screen.getByText('Corretora Horizonte Ltda')).toBeInTheDocument();
    expect(screen.queryByLabelText('Papel de Helena Corretora')).not.toBeInTheDocument();

    // 1) Convite de corretor com sucesso
    fireEvent.click(screen.getByRole('button', { name: 'Convidar corretor' }));
    const dialog = screen.getByRole('dialog');

    const corretorSelect = await within(dialog).findByLabelText('Corretor da carteira');
    await waitFor(() => {
      expect(within(corretorSelect).getByText(/Corretora Pinheiros Ltda/)).toBeInTheDocument();
    });
    fireEvent.change(corretorSelect, { target: { value: 'c-2' } });
    fireEvent.change(within(dialog).getByLabelText('Nome completo'), {
      target: { value: 'Igor Pinheiros' },
    });
    fireEvent.change(within(dialog).getByLabelText('E-mail'), {
      target: { value: 'igor@pinheiros.exemplo.test' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gerar convite de corretor' }));

    expect(await within(dialog).findByLabelText('Link do convite')).toHaveValue(
      'http://localhost:5173/convite#t=token-corretor-123',
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/usuarios/convites-corretor',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({ 'X-Requested-With': 'crm' }),
        body: JSON.stringify({
          nome: 'Igor Pinheiros',
          email: 'igor@pinheiros.exemplo.test',
          corretor_id: 'c-2',
        }),
      }),
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'Concluir' }));

    // 2) E-mail já em uso (409 email_indisponivel)
    modoErro = 'email_indisponivel';
    fireEvent.click(screen.getByRole('button', { name: 'Convidar corretor' }));
    const conflictDialog = screen.getByRole('dialog');
    const selectConflict = await within(conflictDialog).findByLabelText('Corretor da carteira');
    await waitFor(() => {
      expect(within(selectConflict).getByText(/Corretora Horizonte Ltda/)).toBeInTheDocument();
    });
    fireEvent.change(selectConflict, { target: { value: 'c-1' } });
    fireEvent.change(within(conflictDialog).getByLabelText('Nome completo'), {
      target: { value: 'Duplicado Corretor' },
    });
    fireEvent.change(within(conflictDialog).getByLabelText('E-mail'), {
      target: { value: 'helena@corretora.exemplo.test' },
    });
    fireEvent.click(
      within(conflictDialog).getByRole('button', { name: 'Gerar convite de corretor' }),
    );
    expect(await within(conflictDialog).findByRole('alert')).toHaveTextContent(
      'Este e-mail não está disponível para convite.',
    );

    // 3) Tentativa quando o limite do piloto de 5 corretores ativos é atingido (422)
    modoErro = 'limite';
    fireEvent.change(within(conflictDialog).getByLabelText('E-mail'), {
      target: { value: 'sexto@corretora.exemplo.test' },
    });
    fireEvent.click(
      within(conflictDialog).getByRole('button', { name: 'Gerar convite de corretor' }),
    );

    expect(await within(conflictDialog).findByRole('alert')).toHaveTextContent(
      'Limite do piloto atingido: o portal permite no máximo 5 corretores ativos antes da ativação do 2FA.',
    );
  });

  it('usa o domínio retornado no 422 dominio_nao_permitido ao convidar e ao reemitir', async () => {
    window.history.replaceState(null, '', '/usuarios');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/usuarios') && method === 'GET') {
        return jsonResponse(INITIAL_USERS);
      }
      if (url.endsWith('/usuarios/convites') && method === 'POST') {
        return jsonResponse(
          { detail: { codigo: 'dominio_nao_permitido', dominio: 'corretora.exemplo.test' } },
          422,
        );
      }
      if (url.endsWith('/usuarios/u-pendente/convite') && method === 'POST') {
        return jsonResponse(
          { detail: { codigo: 'dominio_nao_permitido', dominio: 'corretora.exemplo.test' } },
          422,
        );
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Usuários' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Convidar usuário' }));

    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Nome completo'), {
      target: { value: 'Fulano Externo' },
    });
    fireEvent.change(within(dialog).getByLabelText('E-mail'), {
      target: { value: 'fulano@externo.test' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gerar convite' }));

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'Só e-mails @corretora.exemplo.test podem ser convidados para a equipe interna.',
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/usuarios/convites',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({
          'X-Requested-With': 'crm',
          'Content-Type': 'application/json',
        }),
      }),
    );

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));

    const diegoRow = screen.getByText('Diego Pendente').closest('tr');
    expect(diegoRow).not.toBeNull();
    fireEvent.click(within(diegoRow!).getByRole('button', { name: 'Reemitir convite' }));

    const reissueDialog = screen.getByRole('dialog');
    fireEvent.click(within(reissueDialog).getByRole('button', { name: 'Confirmar reemissão' }));
    expect(await within(reissueDialog).findByRole('alert')).toHaveTextContent(
      'Só e-mails @corretora.exemplo.test podem ser convidados para a equipe interna.',
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/usuarios/u-pendente/convite',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({ 'X-Requested-With': 'crm' }),
      }),
    );
  });

  it('aceita o formato antigo em string no 422 dominio_nao_permitido sem domínio fixo', async () => {
    window.history.replaceState(null, '', '/usuarios');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/usuarios') && method === 'GET') {
        return jsonResponse(INITIAL_USERS);
      }
      if (url.endsWith('/usuarios/convites') && method === 'POST') {
        return jsonResponse({ detail: 'dominio_nao_permitido' }, 422);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Usuários' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Convidar usuário' }));

    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Nome completo'), {
      target: { value: 'Fulano Externo' },
    });
    fireEvent.change(within(dialog).getByLabelText('E-mail'), {
      target: { value: 'fulano@externo.test' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gerar convite' }));

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent(
      'Só e-mails do domínio interno permitido podem ser convidados para a equipe interna.',
    );
    expect(alert.textContent).not.toContain('tschmid.com.br');
  });
});

describe('UsersPage: filtros, piloto, nova tentativa e confirmações', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  const corretores = (n: number): UsuarioItem[] =>
    Array.from({ length: n }, (_, i) => ({
      id: `u-corr-${i}`,
      nome: `Corretor Portal ${i}`,
      email: `portal${i}@exemplo.test`,
      papel: 'corretor',
      ativo: true,
      pendente: false,
      corretor_id: `c-${i}`,
      corretor_nome: i === 0 ? 'Corretora Horizonte Ltda' : `Corretora ${i}`,
    }));

  function abrir(
    lista: () => Response,
    me: object = GESTOR_ME,
    escrita: () => Response | Promise<Response> = () => new Response(null, { status: 404 }),
  ) {
    window.history.replaceState(null, '', '/usuarios');
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(me);
      if ((init?.method ?? 'GET') !== 'GET') return escrita();
      if (url.endsWith('/usuarios')) return lista();
      return new Response(null, { status: 404 });
    });
    render(<App />);
    return spy;
  }

  const linhas = () => within(screen.getByRole('table')).getAllByRole('row').slice(1);

  it('busca por nome, e-mail e corretora e combina tipo e estado', async () => {
    abrir(() => jsonResponse([...INITIAL_USERS, ...corretores(1)]));
    await screen.findByRole('table');
    const busca = screen.getByLabelText('Buscar usuário');
    for (const termo of ['DIEGO', 'diego@', 'horizonte']) {
      fireEvent.change(busca, { target: { value: termo } });
      expect(linhas()).toHaveLength(1);
    }
    fireEvent.change(busca, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Portal do corretor' }));
    expect(linhas()).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Equipe interna' }));
    expect(linhas()).toHaveLength(4);
    fireEvent.change(screen.getByLabelText('Filtrar por estado'), { target: { value: 'inativo' } });
    expect(linhas()).toHaveLength(1);
    expect(screen.getByText('1 de 5')).toBeInTheDocument();
  });

  it('diferencia filtro sem resultado de lista vazia', async () => {
    abrir(() => jsonResponse(INITIAL_USERS));
    await screen.findByRole('table');
    fireEvent.change(screen.getByLabelText('Buscar usuário'), { target: { value: 'zzz' } });
    expect(screen.getByRole('heading', { name: 'Nenhum usuário com este filtro' })).toBeInTheDocument();
    expect(screen.queryByText('Nenhum usuário encontrado')).not.toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: 'Limpar filtros' })[0]!);
    expect(linhas()).toHaveLength(4);
  });

  it('lista vazia não fala em filtro', async () => {
    abrir(() => jsonResponse([]));
    expect(await screen.findByRole('heading', { name: 'Nenhum usuário encontrado' })).toBeInTheDocument();
    expect(screen.queryByLabelText('Buscar usuário')).not.toBeInTheDocument();
  });

  it('erro de leitura não vira "nenhum usuário" e "Tentar novamente" recarrega', async () => {
    let falhar = true;
    abrir(() => (falhar ? new Response(null, { status: 500 }) : jsonResponse(INITIAL_USERS)));
    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar os usuários.');
    expect(screen.queryByText('Nenhum usuário encontrado')).not.toBeInTheDocument();
    falhar = false;
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByText('Diego Pendente')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it.each([
    [4, false],
    [5, true],
  ])('cota do piloto com %i corretores ativos', async (n, cheia) => {
    abrir(() => jsonResponse([INITIAL_USERS[0], ...corretores(n)]));
    await screen.findByRole('table');
    expect(screen.getByText(`${n} / 5`)).toBeInTheDocument();
    expect(screen.queryByText('Limite do piloto atingido (5 de 5)') !== null).toBe(cheia);
  });

  it('cancelar qualquer confirmação sensível não chama a API', async () => {
    const spy = abrir(() => jsonResponse(INITIAL_USERS), { ...GESTOR_ME, mfa_ativo: true });
    await screen.findByRole('table');
    const casos = [
      ['Diego Pendente', 'Reemitir convite'],
      ['Eva Administrativa', 'Redefinir 2FA'],
      ['Eva Administrativa', 'Redefinir acesso'],
      ['Eva Administrativa', 'Desativar'],
      ['Fábio Inativo', 'Reativar'],
    ] as const;
    for (const [nome, acao] of casos) {
      const linha = within(screen.getByRole('table')).getByText(nome).closest('tr')!;
      fireEvent.click(within(linha).getByRole('button', { name: acao }));
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancelar' }));
    }
    fireEvent.click(screen.getByRole('button', { name: 'Reemitir convite para Diego Pendente' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancelar' }));
    const escritas = spy.mock.calls.filter(([, init]) => (init?.method ?? 'GET') !== 'GET');
    expect(escritas).toEqual([]);
  });

  it.each([
    ['some da lista', 'ativo', () => screen.getByLabelText('Buscar usuário')],
    ['continua na lista', 'todos', (acionador: HTMLElement) => acionador],
  ])('ao desativar, se o botão acionador %s, o foco não se perde', async (_, filtro, destino) => {
    abrir(() => jsonResponse(INITIAL_USERS), GESTOR_ME, () => jsonResponse({}));
    await screen.findByRole('table');
    fireEvent.change(screen.getByLabelText('Filtrar por estado'), { target: { value: filtro } });
    const linha = screen.getByText('Eva Administrativa').closest('tr')!;
    const acionador = within(linha).getByRole('button', { name: 'Desativar' });
    acionador.focus();
    fireEvent.click(acionador);
    const confirmar = screen.getByRole('button', { name: 'Confirmar desativação' });
    confirmar.focus();
    fireEvent.click(confirmar);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(acionador.isConnected).toBe(filtro === 'todos');
    expect(destino(acionador)).toHaveFocus();
  });

  it('reset de 2FA com busca ativa exige confirmar a identidade e envia uma vez só', async () => {
    let responder!: (resposta: Response) => void;
    const pendente = new Promise<Response>((resolve) => {
      responder = resolve;
    });
    const spy = abrir(
      () => jsonResponse(INITIAL_USERS),
      { ...GESTOR_ME, mfa_ativo: true },
      () => pendente,
    );
    await screen.findByRole('table');
    fireEvent.change(screen.getByLabelText('Buscar usuário'), { target: { value: 'Eva' } });
    fireEvent.click(screen.getByRole('button', { name: 'Redefinir 2FA' }));
    const dialogo = within(screen.getByRole('dialog'));
    fireEvent.change(dialogo.getByLabelText('Sua senha'), { target: { value: 'senha-ficticia' } });
    fireEvent.change(dialogo.getByLabelText('Seu código do autenticador'), {
      target: { value: '123456' },
    });
    const enviar = dialogo.getByRole('button', { name: 'Redefinir 2FA' });
    const escritas = () => spy.mock.calls.filter(([, init]) => (init?.method ?? 'GET') !== 'GET');

    fireEvent.click(enviar);
    expect(escritas()).toHaveLength(0);

    fireEvent.click(dialogo.getByRole('checkbox'));
    fireEvent.click(enviar);
    // Enter num campo submete o form mesmo com o botão desabilitado.
    fireEvent.submit(enviar.ownerDocument.getElementById('form-resetar-2fa')!);
    expect(escritas()).toEqual([
      [
        'http://localhost:8000/usuarios/u-ativo/2fa/resetar',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ senha: 'senha-ficticia', codigo_totp: '123456' }),
        }),
      ],
    ]);

    responder(jsonResponse({ link: 'https://exemplo.test/c', expira_em: '2030-01-01T00:00:00Z' }));
    expect(await screen.findByDisplayValue('https://exemplo.test/c')).toBeInTheDocument();
  });
});
