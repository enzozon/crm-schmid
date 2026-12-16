import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Pedido, Socio } from '../../pages/cadastros/api';
import { SociosDialog, valorBR } from './SociosDialog';

// Só dados fictícios (CPF gerado, e-mail @exemplo.com).
const PEDIDO_ID = 'aaaaaaaa-0000-4000-8000-000000000001';
const SOCIO_ID = 'bbbbbbbb-0000-4000-8000-000000000001';

const PEDIDO = {
  id: PEDIDO_ID,
  protocolo: 'ABCDEF0000',
  cnpj: '11444777000161',
  razao_social: 'CORRETORA FICTÍCIA DE TESTE LTDA',
  susep: null,
  cep: null,
  logradouro: null,
  numero: null,
  complemento: null,
  bairro: null,
  cidade: null,
  uf: null,
  contato_nome: null,
  email: null,
  telefone: null,
  whatsapp: null,
  multicalculo: [],
  foco: [],
  producao_ano: null,
  simples: null,
  aliquota_iss: null,
  inscricao_municipal: null,
  origem: 'importado',
  duplicado_de: null,
  autopreenchimento_falhou: false,
  requisitos_versao: {},
  corretor_id: null,
  responsavel_id: null,
  token_expira_em: null,
  token_revogado_em: null,
  criado_em: '2026-12-01T12:00:00Z',
  pares: [],
  aceite: null,
  documentos: [],
  retem_inss: false,
  outra_corretora: false,
  outras_corretoras_cnpj: [],
  capital_social: '10000.00',
} satisfies Pedido;

const SOCIO: Socio = {
  id: SOCIO_ID,
  ordem: 1,
  tipo: 'com_susep',
  responsavel: true,
  nome: 'Socio Ficticio',
  quota: '10000.00',
  susep: 'SUSEP-PF',
  cpf: '00145678903',
  nascimento: '1980-05-20',
  rg: '1234567',
  rg_orgao: 'SSP',
  rg_uf: 'ES',
  rg_emissao: '2000-01-10',
  celular: '27900000000',
  telefone_fixo: null,
  email: 'socio@exemplo.com',
  cep: '29000000',
  logradouro: 'Rua Ficticia',
  numero: '10',
  complemento: null,
  bairro: 'Centro',
  cidade: 'Cidade Ficticia',
  uf: 'ES',
};

type Chamada = { url: string; method: string; body: unknown };

function mockApi(put = new Response(JSON.stringify({ campos_alterados: ['socios'] }), { status: 200 })) {
  const chamadas: Chamada[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = init?.method ?? 'GET';
    chamadas.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url.endsWith('/socios')) {
      return new Response(JSON.stringify([SOCIO]), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    return put;
  });
  return chamadas;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('SociosDialog (spec 026)', () => {
  it('só lê os sócios depois do aviso de auditoria e salva sócios, perguntas e Receita', async () => {
    const chamadas = mockApi();
    const onClose = vi.fn();
    const onRecarregar = vi.fn();
    render(
      <SociosDialog pedido={PEDIDO} onClose={onClose} onRecarregar={onRecarregar} onUnauthorized={vi.fn()} />,
    );
    expect(screen.getByText(/fica\s+registrada na auditoria/)).toBeInTheDocument();
    expect(chamadas).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Ver sócios e registrar leitura' }));
    expect(await screen.findByDisplayValue('00145678903')).toBeInTheDocument();
    fireEvent.change(screen.getByDisplayValue('Socio Ficticio'), { target: { value: 'Socio Ficticio Alterado' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(onRecarregar).toHaveBeenCalled();
    const put = chamadas.find((c) => c.method === 'PUT');
    expect(put?.url).toContain(`/cadastros/pedidos/${PEDIDO_ID}/complemento`);
    expect(put?.body).toMatchObject({
      socios: [{ id: SOCIO_ID, nome: 'Socio Ficticio Alterado', cpf: '00145678903', quota: 10000, responsavel: true }],
      retem_inss: false,
      outra_corretora: false,
      outras_corretoras_cnpj: [],
      capital_social: 10000,
    });
  });

  it('422 de um campo do sócio aponta o sócio e o campo, sem repetir o valor', async () => {
    mockApi(new Response(JSON.stringify({ detail: { campo: 'socios.0.cpf' } }), { status: 422 }));
    render(<SociosDialog pedido={PEDIDO} onClose={vi.fn()} onRecarregar={vi.fn()} onUnauthorized={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Ver sócios e registrar leitura' }));
    await screen.findByDisplayValue('00145678903');
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    const alerta = await screen.findByRole('alert');
    expect(alerta).toHaveTextContent('Sócio 1 — CPF');
    expect(alerta).not.toHaveTextContent('00145678903');
  });

  it('422 de validação com índice mostra a mensagem no campo e foca nele', async () => {
    mockApi(new Response(JSON.stringify({
      detail: [{ loc: ['body', 'socios', 0, 'cpf'], type: 'string_too_short' }],
    }), { status: 422 }));
    render(<SociosDialog pedido={PEDIDO} onClose={vi.fn()} onRecarregar={vi.fn()} onUnauthorized={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Ver sócios e registrar leitura' }));
    const cpf = await screen.findByDisplayValue('00145678903');
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    expect(await screen.findByText(/CPF precisa ter 11 dígitos válidos/)).toBeInTheDocument();
    await waitFor(() => expect(cpf).toHaveFocus());
    expect(cpf).toHaveAttribute('aria-invalid', 'true');
  });

  it('422 de regra do conjunto (SUSEP e soma das cotas) aparece no campo certo', async () => {
    mockApi(new Response(JSON.stringify({ detail: { campo: 'socios.quota' } }), { status: 422 }));
    render(<SociosDialog pedido={PEDIDO} onClose={vi.fn()} onRecarregar={vi.fn()} onUnauthorized={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Ver sócios e registrar leitura' }));
    await screen.findByDisplayValue('00145678903');
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    expect(
      await screen.findByText('A soma das cotas precisa ser igual ao capital social'),
    ).toBeInTheDocument();
    const capital = screen.getByLabelText('Capital social (R$)');
    await waitFor(() => expect(capital).toHaveFocus());
    expect(capital).toHaveAccessibleDescription('A soma das cotas precisa ser igual ao capital social');
  });

  it('lê valores em reais no formato brasileiro e recusa o que não é número', async () => {
    expect(valorBR('50.000,00')).toBe(50000);
    expect(valorBR('R$ 1.234,5')).toBe(1234.5);
    expect(valorBR('1.000')).toBe(1000);
    expect(valorBR('10000.00')).toBe(10000);
    expect(valorBR('')).toBeNull();
    expect(valorBR('abc')).toBeNaN();
    expect(valorBR('1,2,3')).toBeNaN();

    const chamadas = mockApi();
    render(<SociosDialog pedido={PEDIDO} onClose={vi.fn()} onRecarregar={vi.fn()} onUnauthorized={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Ver sócios e registrar leitura' }));
    await screen.findByDisplayValue('00145678903');
    // formato BR no capital e na quota: vai como número, não como null
    fireEvent.change(screen.getByLabelText('Capital social (R$)'), { target: { value: '50.000,00' } });
    fireEvent.change(screen.getByDisplayValue('10000.00'), { target: { value: '50.000,00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(chamadas.some((c) => c.method === 'PUT')).toBe(true));
    expect(chamadas.find((c) => c.method === 'PUT')?.body).toMatchObject({
      capital_social: 50000,
      socios: [{ quota: 50000 }],
    });
  });

  it('capital ilegível não é enviado (nunca apaga o capital por erro de leitura)', async () => {
    const chamadas = mockApi();
    render(<SociosDialog pedido={PEDIDO} onClose={vi.fn()} onRecarregar={vi.fn()} onUnauthorized={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Ver sócios e registrar leitura' }));
    await screen.findByDisplayValue('00145678903');
    fireEvent.change(screen.getByLabelText('Capital social (R$)'), { target: { value: '50 mil' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Capital social');
    expect(chamadas.some((c) => c.method === 'PUT')).toBe(false);
  });
});
