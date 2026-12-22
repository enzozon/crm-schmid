import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const GESTOR_ME = {
  id: 'u-gestor',
  nome: 'Helena Gestora',
  email: 'helena@exemplo.test',
  papel: 'gestor' as const,
};

const COMERCIAL_ME = {
  id: 'u-com-1',
  nome: 'Bruno Comercial',
  email: 'bruno@exemplo.test',
  papel: 'comercial' as const,
};

const SEGURADORAS = [
  { codigo: 'bradesco', nome: 'Bradesco', ordem: 1 },
  { codigo: 'mapfre', nome: 'Mapfre', ordem: 2 },
  { codigo: 'zurich', nome: 'Zurich', ordem: 3 },
];

const RESPONSAVEIS = [
  { id: 'u-com-1', nome: 'Bruno Comercial' },
  { id: 'u-com-2', nome: 'Carla Comercial' },
];

function makeCorretor(overrides: Record<string, unknown> = {}) {
  return {
    id: '11111111-1111-4111-8111-111111111111',
    tipo: 'pj',
    nome: 'ALVORADA CORRETORA DE SEGUROS LTDA',
    nome_fantasia: 'Alvorada Seguros',
    documento: '11444777000161',
    susep: '202010000',
    nascimento: null,
    email: null,
    telefone: null,
    whatsapp: null,
    cep: null,
    logradouro: null,
    numero: null,
    complemento: null,
    bairro: 'Praia do Canto',
    cidade: 'Vitória',
    uf: 'ES',
    ultima_visita: '2026-11-10',
    intervalo_visita_dias: 30,
    situacao_receita: 'ATIVA',
    etapa: 'ativo',
    responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
    fim_parceria_em: null,
    anonimizado_em: null,
    criado_em: '2026-11-01T10:00:00Z',
    atualizado_em: '2026-11-30T10:00:00Z',
    ...overrides,
  };
}

describe('BaseCorretorCadastroPage (/base-corretores/nova e /:id/editar)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('consulta Receita, preenche campos, calcula próxima visita, marca menu Base de Corretores e salva corretora + contato + vínculo', async () => {
    window.history.replaceState(null, '', '/base-corretores/nova');

    const createdId = '99999999-9999-4999-8999-999999999999';
    const createdCorretor = makeCorretor({ id: createdId });
    const capturedRequests: Array<{ url: string; method: string; body: unknown }> = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      const parsedBody = init?.body ? JSON.parse(String(init.body)) : null;

      if (method !== 'GET') {
        capturedRequests.push({ url, method, body: parsedBody });
      }

      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.endsWith('/usuarios/responsaveis')) {
        return jsonResponse(RESPONSAVEIS);
      }
      if (url.endsWith('/base-corretores/receita') && method === 'POST') {
        return jsonResponse({
          razao_social: 'ALVORADA CORRETORA DE SEGUROS LTDA',
          nome_fantasia: 'Alvorada Seguros',
          municipio: 'Vitória',
          bairro: 'Praia do Canto',
          uf: 'ES',
          situacao: 'ATIVA',
        });
      }
      if (url.endsWith('/corretores') && method === 'POST') {
        return jsonResponse(createdCorretor, 201);
      }
      if (url.endsWith(`/base-corretores/${createdId}/contatos`) && method === 'POST') {
        return jsonResponse(
          {
            id: 'ct-novo',
            nome: 'Fernanda Lemos',
            cargo: 'Sócia',
            telefone: '(27) 99000-1234',
            email: 'fernanda@alvorada.test',
            principal: true,
          },
          201,
        );
      }
      if (url.endsWith(`/base-corretores/${createdId}/vinculos/bradesco`) && method === 'PUT') {
        return jsonResponse({ pedidos_concluidos: 1, pedidos_com_robo: 0 });
      }
      if (url.endsWith(`/corretores/${createdId}`) && method === 'GET') {
        return jsonResponse(createdCorretor);
      }
      if (url.endsWith(`/base-corretores/${createdId}`) && method === 'GET') {
        return jsonResponse({
          id: createdId,
          situacoes: [{ seguradora: 'bradesco', situacao: 'cadastrado', fonte: 'manual' }],
          contatos: [],
          ultima_visita: '2026-11-10',
          intervalo_visita_dias: 30,
          proxima_visita: '2026-12-10',
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Nova corretora' })).toBeInTheDocument();

    // Menu lateral marca "Base de Corretores" (e não Carteira nem Fila de revisão)
    const nav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(nav).getByRole('link', { name: 'Base de Corretores' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(within(nav).getByRole('link', { name: 'Carteira' })).not.toHaveAttribute('aria-current');
    expect(within(nav).getByRole('link', { name: 'Fila de revisão' })).not.toHaveAttribute(
      'aria-current',
    );

    // Aguarda carregar catálogo de seguradoras e responsáveis
    await waitFor(() => {
      expect(screen.getByLabelText('Situação na Bradesco')).toBeInTheDocument();
      expect(screen.getByRole('option', { name: 'Bruno Comercial' })).toBeInTheDocument();
    });

    // Consulta Receita
    fireEvent.change(screen.getByLabelText('CNPJ *'), { target: { value: '11444777000161' } });
    expect(screen.getByLabelText('CNPJ *')).toHaveValue('11.444.777/0001-61');

    fireEvent.click(screen.getByRole('button', { name: 'Consultar Receita' }));

    expect(await screen.findByText(/Receita Federal: ATIVA/i)).toBeInTheDocument();
    expect(screen.getByLabelText('Razão social *')).toHaveValue(
      'ALVORADA CORRETORA DE SEGUROS LTDA',
    );
    expect(screen.getByLabelText('Nome fantasia')).toHaveValue('Alvorada Seguros');
    expect(screen.getByLabelText('Cidade')).toHaveValue('Vitória');
    expect(screen.getByLabelText('Bairro')).toHaveValue('Praia do Canto');
    expect(screen.getByLabelText('UF')).toHaveValue('ES');

    // Completa SUSEP, etapa, responsável, agenda de visitas
    fireEvent.change(screen.getByLabelText(/^SUSEP/), { target: { value: '202010000' } });
    fireEvent.change(screen.getByLabelText('Etapa'), { target: { value: 'ativo' } });
    fireEvent.change(screen.getByLabelText(/^Responsável/), { target: { value: 'u-com-1' } });
    fireEvent.change(screen.getByLabelText('Última visita'), { target: { value: '2026-11-10' } });
    fireEvent.change(screen.getByLabelText('Intervalo (dias)'), { target: { value: '30' } });
    expect(screen.getByLabelText('Próxima visita (calculada)')).toHaveValue('2026-12-10');

    // Preenche contato e garante que não existe botão excluir/remover
    fireEvent.change(screen.getByLabelText('Nome do contato'), {
      target: { value: 'Fernanda Lemos' },
    });
    fireEvent.change(screen.getByLabelText('Cargo'), { target: { value: 'Sócia' } });
    fireEvent.change(screen.getByLabelText('Telefone'), {
      target: { value: '(27) 99000-1234' },
    });
    fireEvent.change(screen.getByLabelText('E-mail'), {
      target: { value: 'fernanda@alvorada.test' },
    });
    expect(screen.queryByRole('button', { name: /excluir|remover/i })).not.toBeInTheDocument();

    // Seleciona situação na Bradesco
    fireEvent.change(screen.getByLabelText('Situação na Bradesco'), {
      target: { value: 'cadastrado' },
    });

    // Submete cadastro
    fireEvent.click(screen.getByRole('button', { name: 'Salvar corretora' }));

    await waitFor(() => {
      expect(window.location.pathname).toBe(`/corretores/${createdId}`);
    });

    expect(capturedRequests).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          method: 'POST',
          url: expect.stringMatching(/\/base-corretores\/receita$/),
          body: { cnpj: '11444777000161' },
        }),
        expect.objectContaining({
          method: 'POST',
          url: expect.stringMatching(/\/corretores$/),
          body: expect.objectContaining({
            tipo: 'pj',
            nome: 'ALVORADA CORRETORA DE SEGUROS LTDA',
            documento: '11444777000161',
            ultima_visita: '2026-11-10',
            intervalo_visita_dias: 30,
            responsavel_id: 'u-com-1',
          }),
        }),
        expect.objectContaining({
          method: 'POST',
          url: expect.stringMatching(new RegExp(`/base-corretores/${createdId}/contatos$`)),
          body: expect.objectContaining({
            nome: 'Fernanda Lemos',
            telefone: '(27) 99000-1234',
            email: 'fernanda@alvorada.test',
          }),
        }),
        expect.objectContaining({
          method: 'PUT',
          url: expect.stringMatching(new RegExp(`/base-corretores/${createdId}/vinculos/bradesco$`)),
          body: { situacao: 'cadastrado' },
        }),
      ]),
    );
    expect(await screen.findByText('1 pedido de cadastro concluído.')).toBeInTheDocument();
  }, 20_000); // fluxo longo (Receita + contato + vínculo): 5 s padrão estoura com a máquina carregada

  it('nunca sobrescreve campos já preenchidos sem confirmação e trata erros 404/422/503 da Receita', async () => {
    window.history.replaceState(null, '', '/base-corretores/nova');

    let receitaCall = 0;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.endsWith('/usuarios/responsaveis')) {
        return jsonResponse(RESPONSAVEIS);
      }
      if (url.endsWith('/base-corretores/receita') && method === 'POST') {
        receitaCall += 1;
        if (receitaCall === 1) {
          return jsonResponse({ detail: 'cnpj_nao_encontrado' }, 404);
        }
        if (receitaCall === 2) {
          return jsonResponse({ detail: 'CNPJ inválido' }, 422);
        }
        if (receitaCall === 3) {
          return jsonResponse({ detail: 'receita_indisponivel' }, 503);
        }
        return jsonResponse({
          razao_social: 'RAZAO DA RECEITA LTDA',
          nome_fantasia: 'Fantasia Receita',
          municipio: 'Vila Velha',
          bairro: 'Centro',
          uf: 'ES',
          situacao: 'BAIXADA',
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Nova corretora' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('CNPJ *'), { target: { value: '11444777000161' } });
    fireEvent.change(screen.getByLabelText('Razão social *'), {
      target: { value: 'RAZAO MANUAL DIGITADA' },
    });

    // 404
    fireEvent.click(screen.getByRole('button', { name: 'Consultar Receita' }));
    expect(await screen.findByText('CNPJ não encontrado na Receita Federal.')).toBeInTheDocument();

    // 422
    fireEvent.click(screen.getByRole('button', { name: 'Consultar Receita' }));
    expect(await screen.findByText('CNPJ inválido para consulta na Receita.')).toBeInTheDocument();

    // 503
    fireEvent.click(screen.getByRole('button', { name: 'Consultar Receita' }));
    expect(
      await screen.findByText('Consulta à Receita indisponível no momento.'),
    ).toBeInTheDocument();

    // 200 com campo já preenchido: NÃO sobrescreve razão social, preenche cidade vazia, mostra comparação
    fireEvent.click(screen.getByRole('button', { name: 'Consultar Receita' }));
    expect(await screen.findByText(/Receita Federal: BAIXADA/i)).toBeInTheDocument();
    expect(screen.getByLabelText('Razão social *')).toHaveValue('RAZAO MANUAL DIGITADA');
    expect(screen.getByLabelText('Cidade')).toHaveValue('Vila Velha');
    expect(screen.getByText(/não foram sobrescritos automaticamente/i)).toBeInTheDocument();

    // Só sobrescreve ao clicar explicitamente em "Aplicar dados da Receita"
    fireEvent.click(screen.getByRole('button', { name: 'Aplicar dados da Receita' }));
    expect(screen.getByLabelText('Razão social *')).toHaveValue('RAZAO DA RECEITA LTDA');
  });

  it('quando PUT vínculo retorna 409 (anonimizada), exibe aviso e mantém corretora e contatos salvos', async () => {
    window.history.replaceState(null, '', '/base-corretores/nova');

    const createdId = '88888888-8888-4888-8888-888888888888';
    let postCorretorChamado = false;
    let postContatoChamado = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.endsWith('/corretores') && method === 'POST') {
        postCorretorChamado = true;
        return jsonResponse(makeCorretor({ id: createdId }), 201);
      }
      if (url.endsWith(`/base-corretores/${createdId}/contatos`) && method === 'POST') {
        postContatoChamado = true;
        return jsonResponse(
          {
            id: 'ct-1',
            nome: 'Carlos Sócio',
            cargo: null,
            telefone: '(27) 98888-0000',
            email: null,
            principal: true,
          },
          201,
        );
      }
      if (url.includes(`/base-corretores/${createdId}/vinculos/`) && method === 'PUT') {
        return jsonResponse({ detail: 'corretor_anonimizado' }, 409);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Nova corretora' })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByLabelText('Situação na Mapfre')).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText('CNPJ *'), { target: { value: '11444777000161' } });
    fireEvent.change(screen.getByLabelText('Razão social *'), {
      target: { value: 'DELTA CORRETORA LTDA' },
    });
    fireEvent.change(screen.getByLabelText('Nome do contato'), {
      target: { value: 'Carlos Sócio' },
    });
    fireEvent.change(screen.getByLabelText('Telefone'), {
      target: { value: '(27) 98888-0000' },
    });
    fireEvent.change(screen.getByLabelText('Situação na Mapfre'), {
      target: { value: 'filial' },
    });

    fireEvent.click(screen.getByRole('button', { name: 'Salvar corretora' }));

    expect(
      await screen.findByText(/situação não foi gravada: a corretora está anonimizada/i),
    ).toBeInTheDocument();
    expect(postCorretorChamado).toBe(true);
    expect(postContatoChamado).toBe(true);
    expect(screen.getByRole('link', { name: 'Abrir ficha' })).toHaveAttribute(
      'href',
      `/corretores/${createdId}`,
    );
  });

  it.each([
    [409, /situação não foi gravada: a corretora está anonimizada/i],
    [500, /Não foi possível salvar a corretora agora/i],
  ])(
    'se a segunda situação falha com %i, mostra também o pedido que a primeira concluiu',
    async (status, erro) => {
      window.history.replaceState(null, '', '/base-corretores/nova');
      const createdId = '77777777-7777-4777-8777-777777777777';

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = typeof input === 'string' ? input : input.toString();
        const method = (init?.method ?? 'GET').toUpperCase();
        if (url.endsWith('/auth/me')) return jsonResponse(COMERCIAL_ME);
        if (url.endsWith('/base-corretores/seguradoras')) return jsonResponse(SEGURADORAS);
        if (url.endsWith('/corretores') && method === 'POST') {
          return jsonResponse(makeCorretor({ id: createdId }), 201);
        }
        if (url.endsWith('/vinculos/bradesco') && method === 'PUT') {
          return jsonResponse({ pedidos_concluidos: 1, pedidos_com_robo: 0 });
        }
        if (url.endsWith('/vinculos/mapfre') && method === 'PUT') {
          return jsonResponse({}, status);
        }
        return new Response(null, { status: 404 });
      });

      render(<App />);
      await screen.findByLabelText('Situação na Mapfre');
      fireEvent.change(screen.getByLabelText('CNPJ *'), { target: { value: '11444777000161' } });
      fireEvent.change(screen.getByLabelText('Razão social *'), {
        target: { value: 'DELTA CORRETORA LTDA' },
      });
      for (const seguradora of ['Bradesco', 'Mapfre']) {
        fireEvent.change(screen.getByLabelText(`Situação na ${seguradora}`), {
          target: { value: 'cadastrado' },
        });
      }
      fireEvent.click(screen.getByRole('button', { name: 'Salvar corretora' }));

      expect(await screen.findByText(erro)).toBeInTheDocument();
      expect(screen.getByText(/1 pedido de cadastro concluído\./)).toBeInTheDocument();
    },
  );

  it('edição em /base-corretores/:id/editar atualiza contato via PATCH, marca menu e bloqueia comercial de outra carteira', async () => {
    const cid = '11111111-1111-4111-8111-111111111111';
    window.history.replaceState(null, '', `/base-corretores/${cid}/editar`);

    let patchContatoBody: unknown = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.endsWith('/usuarios/responsaveis')) {
        return jsonResponse(RESPONSAVEIS);
      }
      if (url.endsWith(`/corretores/${cid}`) && method === 'GET') {
        return jsonResponse(makeCorretor({ id: cid }));
      }
      if (url.endsWith(`/corretores/${cid}`) && method === 'PATCH') {
        return jsonResponse(makeCorretor({ id: cid }));
      }
      if (url.endsWith(`/base-corretores/${cid}`) && method === 'GET') {
        return jsonResponse({
          id: cid,
          situacoes: [
            { seguradora: 'bradesco', situacao: 'cadastrado', fonte: 'manual' },
            { seguradora: 'mapfre', situacao: null, fonte: null },
          ],
          contatos: [
            {
              id: 'ct-existente',
              nome: 'Mariana Sócia',
              cargo: 'Diretora',
              telefone: '(27) 99999-0001',
              email: 'mariana@alvorada.test',
              principal: true,
            },
          ],
          ultima_visita: '2026-11-10',
          intervalo_visita_dias: 30,
          proxima_visita: '2026-12-10',
        });
      }
      if (url.endsWith(`/base-corretores/${cid}/contatos/ct-existente`) && method === 'PATCH') {
        patchContatoBody = JSON.parse(String(init?.body));
        return jsonResponse({
          id: 'ct-existente',
          nome: 'Mariana Atualizada',
          cargo: 'Diretora',
          telefone: '(27) 99999-0001',
          email: 'mariana@alvorada.test',
          principal: true,
        });
      }
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);

    expect(await screen.findByRole('heading', { name: 'Editar corretora' })).toBeInTheDocument();

    // Menu marca Base de Corretores
    const nav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(nav).getByRole('link', { name: 'Base de Corretores' })).toHaveAttribute(
      'aria-current',
      'page',
    );

    // Contato existente carregado sem botão excluir
    const nomeContato = screen.getByLabelText('Nome do contato');
    expect(nomeContato).toHaveValue('Mariana Sócia');
    expect(screen.queryByRole('button', { name: /excluir|remover/i })).not.toBeInTheDocument();

    fireEvent.change(nomeContato, { target: { value: 'Mariana Atualizada' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar alterações' }));

    await waitFor(() => {
      expect(patchContatoBody).toEqual(
        expect.objectContaining({ nome: 'Mariana Atualizada', principal: true }),
      );
    });

    unmount();

    // Comercial tentando editar corretora de outro responsável é bloqueado
    window.history.replaceState(null, '', `/base-corretores/${cid}/editar`);
    vi.restoreAllMocks();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.endsWith(`/corretores/${cid}`)) {
        return jsonResponse(
          makeCorretor({
            id: cid,
            responsavel: { id: 'u-com-2', nome: 'Carla Comercial', valido: true },
          }),
        );
      }
      if (url.endsWith(`/base-corretores/${cid}`)) {
        return jsonResponse({
          id: cid,
          situacoes: [],
          contatos: [],
          ultima_visita: null,
          intervalo_visita_dias: null,
          proxima_visita: null,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Edição não permitida' })).toBeInTheDocument();
  });

  it('conserva o ID de cada contato salvo antes do próximo para não duplicar em falha parcial', async () => {
    window.history.replaceState(null, '', '/base-corretores/nova');

    const createdId = '77777777-7777-4777-8777-777777777777';
    const createdCorretor = makeCorretor({ id: createdId });
    const postContatoNomes: string[] = [];
    let segundoContatoTentativas = 0;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.endsWith('/corretores') && method === 'POST') {
        return jsonResponse(createdCorretor, 201);
      }
      if (url.endsWith(`/corretores/${createdId}`) && method === 'PATCH') {
        return jsonResponse(createdCorretor);
      }
      if (url.endsWith(`/base-corretores/${createdId}/contatos`) && method === 'POST') {
        const body = JSON.parse(String(init?.body)) as {
          nome: string | null;
          cargo: string | null;
          telefone: string | null;
          email: string | null;
          principal: boolean;
        };
        postContatoNomes.push(body.nome ?? '');
        if (body.nome === 'Primeiro Contato') {
          return jsonResponse(
            {
              id: 'ct-salvo-1',
              nome: body.nome,
              cargo: body.cargo,
              telefone: body.telefone,
              email: body.email,
              principal: body.principal,
            },
            201,
          );
        }
        segundoContatoTentativas += 1;
        if (segundoContatoTentativas === 1) {
          return jsonResponse({ detail: 'erro_temporario' }, 500);
        }
        return jsonResponse(
          {
            id: 'ct-salvo-2',
            nome: body.nome,
            cargo: body.cargo,
            telefone: body.telefone,
            email: body.email,
            principal: body.principal,
          },
          201,
        );
      }
      if (url.endsWith(`/corretores/${createdId}`) && method === 'GET') {
        return jsonResponse(createdCorretor);
      }
      if (url.endsWith(`/base-corretores/${createdId}`) && method === 'GET') {
        return jsonResponse({
          id: createdId,
          situacoes: [],
          contatos: [],
          ultima_visita: null,
          intervalo_visita_dias: null,
          proxima_visita: null,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Nova corretora' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('CNPJ *'), { target: { value: '11444777000161' } });
    fireEvent.change(screen.getByLabelText('Razão social *'), {
      target: { value: 'ALVORADA CORRETORA DE SEGUROS LTDA' },
    });

    // Adiciona segundo contato e preenche ambos
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar contato' }));
    const nomeInputs = screen.getAllByLabelText('Nome do contato');
    expect(nomeInputs).toHaveLength(2);
    fireEvent.change(nomeInputs[0]!, { target: { value: 'Primeiro Contato' } });
    fireEvent.change(nomeInputs[1]!, { target: { value: 'Segundo Contato' } });

    // Primeira tentativa: 1º contato grava e 2º falha com 500
    fireEvent.click(screen.getByRole('button', { name: 'Salvar corretora' }));

    expect(
      await screen.findByText('Não foi possível salvar a corretora agora. Tente novamente.'),
    ).toBeInTheDocument();
    expect(screen.getByText('Salvo')).toBeInTheDocument();
    expect(screen.getByText('Novo')).toBeInTheDocument();

    // Nova tentativa: 1º contato NÃO é reenviado via POST; apenas o 2º é gravado
    fireEvent.click(screen.getByRole('button', { name: 'Salvar corretora' }));

    await waitFor(() => {
      expect(window.location.pathname).toBe(`/corretores/${createdId}`);
    });

    expect(postContatoNomes).toEqual([
      'Primeiro Contato',
      'Segundo Contato',
      'Segundo Contato',
    ]);
  });

  it('compara resposta da Receita com o formulário atual e invalida consulta/diffs ao trocar o CNPJ', async () => {
    window.history.replaceState(null, '', '/base-corretores/nova');

    const pendingReceita: Array<(response: Response) => void> = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(jsonResponse(COMERCIAL_ME));
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return Promise.resolve(jsonResponse(SEGURADORAS));
      }
      if (url.endsWith('/base-corretores/receita') && method === 'POST') {
        return new Promise<Response>((resolve) => {
          pendingReceita.push(resolve);
        });
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Nova corretora' })).toBeInTheDocument();

    // 1. Consulta com Razão Social inicialmente vazia; usuário digita antes da resposta chegar
    fireEvent.change(screen.getByLabelText('CNPJ *'), { target: { value: '11444777000161' } });
    fireEvent.click(screen.getByRole('button', { name: 'Consultar Receita' }));

    await waitFor(() => {
      expect(pendingReceita).toHaveLength(1);
    });

    fireEvent.change(screen.getByLabelText('Razão social *'), {
      target: { value: 'RAZAO DIGITADA DURANTE CONSULTA' },
    });

    // Resposta da Receita chega: não pode sobrescrever Razão Social; deve gerar diff com o valor atual
    pendingReceita[0]!(
      jsonResponse({
        razao_social: 'RAZAO DA RECEITA LTDA',
        nome_fantasia: null,
        municipio: 'Vitória',
        bairro: null,
        uf: 'ES',
        situacao: 'ATIVA',
      }),
    );

    const receitaHeading = await screen.findByText(/Receita Federal: ATIVA/i);
    const receitaBox = receitaHeading.closest('[role="status"]') as HTMLElement;
    expect(receitaBox).not.toBeNull();
    expect(screen.getByLabelText('Razão social *')).toHaveValue('RAZAO DIGITADA DURANTE CONSULTA');
    expect(screen.getByLabelText('Cidade')).toHaveValue('Vitória');
    expect(within(receitaBox).getByText('RAZAO DIGITADA DURANTE CONSULTA')).toBeInTheDocument();
    expect(within(receitaBox).getByText('RAZAO DA RECEITA LTDA')).toBeInTheDocument();
    expect(
      within(receitaBox).getByRole('button', { name: 'Aplicar dados da Receita' }),
    ).toBeInTheDocument();

    // 2. Trocar o CNPJ limpa os diffs pendentes e feedback da consulta anterior
    fireEvent.change(screen.getByLabelText('CNPJ *'), { target: { value: '11222333000181' } });

    expect(screen.queryByText(/Receita Federal:/i)).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Aplicar dados da Receita' }),
    ).not.toBeInTheDocument();

    // 3. Consulta em voo invalidada ao trocar o CNPJ antes da resposta chegar
    fireEvent.change(screen.getByLabelText('Bairro'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Consultar Receita' }));

    await waitFor(() => {
      expect(pendingReceita).toHaveLength(2);
    });

    // Troca o CNPJ enquanto a segunda consulta está pendente
    fireEvent.change(screen.getByLabelText('CNPJ *'), { target: { value: '11444777000161' } });

    // Resposta antiga resolve depois da troca: deve ser ignorada
    pendingReceita[1]!(
      jsonResponse({
        razao_social: 'OUTRA CORRETORA ANTIGA LTDA',
        nome_fantasia: 'Fantasia Antiga',
        municipio: 'Serra',
        bairro: 'Laranjeiras',
        uf: 'ES',
        situacao: 'BAIXADA',
      }),
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Consultar Receita' })).not.toBeDisabled();
    });

    expect(screen.queryByText(/Receita Federal:/i)).not.toBeInTheDocument();
    expect(screen.getByLabelText('Bairro')).toHaveValue('');
    expect(screen.getByLabelText('Nome fantasia')).toHaveValue('');
    expect(screen.getByLabelText('Razão social *')).toHaveValue('RAZAO DIGITADA DURANTE CONSULTA');
  });

  it('permite salvar edição não relacionada em corretora ativa sem SUSEP, mas valida se etapa mudar para ativo ou SUSEP for alterada', async () => {
    const cid = '22222222-2222-4222-8222-222222222222';
    window.history.replaceState(null, '', `/base-corretores/${cid}/editar`);

    const corretoraSemSusep = makeCorretor({
      id: cid,
      etapa: 'ativo',
      susep: null,
      ultima_visita: '2026-11-10',
    });

    let patchCorretorBody: Record<string, unknown> | null = null;
    let patchContatoBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/base-corretores/seguradoras')) {
        return jsonResponse(SEGURADORAS);
      }
      if (url.endsWith('/usuarios/responsaveis')) {
        return jsonResponse(RESPONSAVEIS);
      }
      if (url.endsWith(`/corretores/${cid}`) && method === 'GET') {
        return jsonResponse(corretoraSemSusep);
      }
      if (url.endsWith(`/corretores/${cid}`) && method === 'PATCH') {
        patchCorretorBody = JSON.parse(String(init?.body)) as Record<string, unknown>;
        return jsonResponse({ ...corretoraSemSusep, ...patchCorretorBody });
      }
      if (url.endsWith(`/base-corretores/${cid}`) && method === 'GET') {
        return jsonResponse({
          id: cid,
          situacoes: [],
          contatos: [
            {
              id: 'ct-1',
              nome: 'Joana Sócia',
              cargo: null,
              telefone: '(27) 99999-1111',
              email: null,
              principal: true,
            },
          ],
          ultima_visita: '2026-11-10',
          intervalo_visita_dias: 30,
          proxima_visita: '2026-12-10',
        });
      }
      if (url.endsWith(`/base-corretores/${cid}/contatos/ct-1`) && method === 'PATCH') {
        patchContatoBody = JSON.parse(String(init?.body)) as Record<string, unknown>;
        return jsonResponse({
          id: 'ct-1',
          nome: 'Joana Atualizada',
          cargo: null,
          telefone: '(27) 99999-1111',
          email: null,
          principal: true,
        });
      }
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Editar corretora' })).toBeInTheDocument();

    // 1. Se alterar a SUSEP para um valor inválido, continua bloqueando
    fireEvent.change(screen.getByLabelText(/^SUSEP/), { target: { value: 'abc' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar alterações' }));
    expect(await screen.findByText('Código SUSEP inválido.')).toBeInTheDocument();
    expect(patchCorretorBody).toBeNull();

    // 2. Ao restaurar SUSEP vazia (sem alterar etapa/SUSEP) e editar visita + contato, salva normalmente
    fireEvent.change(screen.getByLabelText(/^SUSEP/), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Última visita'), { target: { value: '2026-11-25' } });
    fireEvent.change(screen.getByLabelText('Nome do contato'), {
      target: { value: 'Joana Atualizada' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar alterações' }));

    await waitFor(() => {
      expect(window.location.pathname).toBe(`/corretores/${cid}`);
    });
    expect(patchCorretorBody).toEqual(
      expect.objectContaining({ ultima_visita: '2026-11-25', etapa: 'ativo' }),
    );
    expect(patchCorretorBody).not.toHaveProperty('susep');
    expect(patchContatoBody).toEqual(expect.objectContaining({ nome: 'Joana Atualizada' }));

    unmount();

    // 3. Prospecto sem SUSEP: mudar etapa para "ativo" continua exigindo SUSEP
    window.history.replaceState(null, '', `/base-corretores/${cid}/editar`);
    vi.restoreAllMocks();
    const prospectoSemSusep = makeCorretor({ id: cid, etapa: 'prospecto', susep: null });
    let patchChamadoProspecto = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/base-corretores/seguradoras')) return jsonResponse(SEGURADORAS);
      if (url.endsWith('/usuarios/responsaveis')) return jsonResponse(RESPONSAVEIS);
      if (url.endsWith(`/corretores/${cid}`) && method === 'GET') {
        return jsonResponse(prospectoSemSusep);
      }
      if (url.endsWith(`/corretores/${cid}`) && method === 'PATCH') {
        patchChamadoProspecto = true;
        return jsonResponse(prospectoSemSusep);
      }
      if (url.endsWith(`/base-corretores/${cid}`) && method === 'GET') {
        return jsonResponse({
          id: cid,
          situacoes: [],
          contatos: [],
          ultima_visita: null,
          intervalo_visita_dias: null,
          proxima_visita: null,
        });
      }
      return new Response(null, { status: 404 });
    });

    const { unmount: unmount2 } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Editar corretora' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Etapa'), { target: { value: 'ativo' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar alterações' }));

    expect(
      await screen.findByText('SUSEP é obrigatória para corretora ativa.'),
    ).toBeInTheDocument();
    expect(patchChamadoProspecto).toBe(false);

    unmount2();

    // 4. Corretora ativa com SUSEP preenchida: limpar a SUSEP continua bloqueando
    window.history.replaceState(null, '', `/base-corretores/${cid}/editar`);
    vi.restoreAllMocks();
    const ativaComSusep = makeCorretor({ id: cid, etapa: 'ativo', susep: '202010000' });
    let patchChamadoLimpar = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.endsWith('/base-corretores/seguradoras')) return jsonResponse(SEGURADORAS);
      if (url.endsWith('/usuarios/responsaveis')) return jsonResponse(RESPONSAVEIS);
      if (url.endsWith(`/corretores/${cid}`) && method === 'GET') {
        return jsonResponse(ativaComSusep);
      }
      if (url.endsWith(`/corretores/${cid}`) && method === 'PATCH') {
        patchChamadoLimpar = true;
        return jsonResponse(ativaComSusep);
      }
      if (url.endsWith(`/base-corretores/${cid}`) && method === 'GET') {
        return jsonResponse({
          id: cid,
          situacoes: [],
          contatos: [],
          ultima_visita: null,
          intervalo_visita_dias: null,
          proxima_visita: null,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Editar corretora' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/^SUSEP/), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar alterações' }));

    expect(
      await screen.findByText('SUSEP é obrigatória para corretora ativa.'),
    ).toBeInTheDocument();
    expect(patchChamadoLimpar).toBe(false);
  });
});
