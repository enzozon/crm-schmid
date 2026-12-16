import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Pedido } from '../../pages/cadastros/api';
import { EditarPedidoDialog } from './EditarPedidoDialog';

// Só dados fictícios.
const PEDIDO_ID = 'aaaaaaaa-0000-4000-8000-000000000001';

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
  outras_corretoras_cnpj: [],
} satisfies Pedido;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

type Chamada = { url: string; method: string; body: unknown };

function mockApi(respostas: { patch?: Response; put?: Response } = {}) {
  const chamadas: Chamada[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = init?.method ?? 'GET';
    chamadas.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url.endsWith('/bancarios/mascarados')) {
      return json({
        banco_codigo: '000',
        agencia: '•••00',
        conta: '•••12',
        digito: '•••',
        pix_tipo: null,
        pix_chave: null,
      });
    }
    if (url.includes('/cadastros/cep/01001000')) {
      return json({
        cep: '01001000',
        logradouro: 'Praça Fictícia',
        bairro: 'Centro',
        cidade: 'São Paulo',
        uf: 'SP',
      });
    }
    if (method === 'PATCH') return respostas.patch ?? json({ campos_alterados: ['cep'] });
    if (method === 'PUT') return respostas.put ?? json({ campos_alterados: ['conta'] });
    return json({ detail: 'Não encontrado' }, 404);
  });
  return chamadas;
}

function abrir() {
  const onClose = vi.fn();
  const onRecarregar = vi.fn();
  render(
    <EditarPedidoDialog
      pedido={PEDIDO}
      onClose={onClose}
      onRecarregar={onRecarregar}
      onUnauthorized={vi.fn()}
    />,
  );
  return { onClose, onRecarregar };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('EditarPedidoDialog', () => {
  it('mostra CNPJ travado e bancários mascarados', async () => {
    mockApi();
    abrir();
    expect(screen.getByText('11.444.777/0001-61')).toBeInTheDocument();
    expect(screen.queryByLabelText('CNPJ')).not.toBeInTheDocument();
    expect(await screen.findByText('•••12')).toBeInTheDocument();
  });

  it('autopreenche pelo CEP, envia só o que mudou e recarrega', async () => {
    const chamadas = mockApi();
    const { onClose, onRecarregar } = abrir();
    fireEvent.change(screen.getByLabelText('Número'), { target: { value: '100' } });
    fireEvent.change(screen.getByLabelText('CEP'), { target: { value: '01001000' } });
    await waitFor(() => expect(screen.getByLabelText('Cidade')).toHaveValue('São Paulo'));
    expect(screen.getByLabelText('Número')).toHaveValue('100');
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(onRecarregar).toHaveBeenCalled();
    const patch = chamadas.find((c) => c.method === 'PATCH');
    expect(patch?.url).toContain(`/cadastros/pedidos/${PEDIDO_ID}`);
    expect(patch?.body).toEqual({
      cep: '01001-000',
      logradouro: 'Praça Fictícia',
      numero: '100',
      bairro: 'Centro',
      cidade: 'São Paulo',
      uf: 'SP',
    });
    expect(chamadas.some((c) => c.method === 'PUT')).toBe(false);
  });

  it('troca os bancários redigitando tudo', async () => {
    const chamadas = mockApi();
    const { onClose } = abrir();
    await screen.findByText('•••12');
    fireEvent.click(screen.getByLabelText('Trocar dados bancários'));
    fireEvent.change(screen.getByLabelText('Banco (código)'), { target: { value: '001' } });
    fireEvent.change(screen.getByLabelText('Agência'), { target: { value: '1234' } });
    fireEvent.change(screen.getByLabelText('Conta'), { target: { value: '98765' } });
    fireEvent.change(screen.getByLabelText('Dígito'), { target: { value: '0' } });
    fireEvent.change(screen.getByLabelText('Dígito da agência'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(chamadas.some((c) => c.method === 'PATCH')).toBe(false);
    expect(chamadas.find((c) => c.method === 'PUT')?.body).toEqual({
      banco_codigo: '001',
      agencia: '1234',
      conta: '98765',
      digito: '0',
      agencia_digito: 'x',
    });
  });

  it('marca o campo do 422 e explica o 409 do robô', async () => {
    mockApi({ patch: json({ detail: { campo: 'email' } }, 422) });
    const { onClose } = abrir();
    fireEvent.change(screen.getByLabelText('E-mail'), { target: { value: 'invalido' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    expect(await screen.findByText('Revise o campo “E-mail”.')).toBeInTheDocument();
    expect(screen.getByLabelText('E-mail')).toHaveAttribute('aria-invalid', 'true');
    expect(onClose).not.toHaveBeenCalled();

    vi.restoreAllMocks();
    mockApi({ patch: json({ detail: 'robo_em_execucao' }, 409) });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    expect(await screen.findByText(/robô está trabalhando/)).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('edita foco, multicálculo e produção; valor gravado fora da lista continua e não se perde', async () => {
    const chamadas = mockApi();
    const { onClose } = (() => {
      const onClose = vi.fn();
      render(
        <EditarPedidoDialog
          pedido={{ ...PEDIDO, foco: ['Segmento antigo'], multicalculo: ['Quiver'], producao_ano: '123.456' }}
          onClose={onClose}
          onRecarregar={vi.fn()}
          onUnauthorized={vi.fn()}
        />,
      );
      return { onClose };
    })();
    expect(screen.getByLabelText('Produção do último ano (R$)')).toHaveValue('123,456');
    const legado = screen.getByRole('checkbox', { name: 'Segmento antigo' });
    expect(legado).toBeChecked();
    fireEvent.click(legado);
    expect(legado).toBeInTheDocument();
    expect(legado).not.toBeChecked();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Garantia' }));
    fireEvent.click(legado);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Quiver' }));
    fireEvent.change(screen.getByLabelText('Produção do último ano (R$)'), {
      target: { value: '1.500.000,50' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(chamadas.find((c) => c.method === 'PATCH')?.body).toEqual({
      foco: ['Garantia', 'Segmento antigo'],
      multicalculo: [],
      producao_ano: 1500000.5,
    });
  });

  it('recusa produção que não é número, sem chamar a API', async () => {
    const chamadas = mockApi();
    abrir();
    fireEvent.change(screen.getByLabelText('Produção do último ano (R$)'), { target: { value: 'abc' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }));
    expect(await screen.findByText(/Informe um valor em reais/)).toBeInTheDocument();
    expect(chamadas.some((c) => c.method === 'PATCH')).toBe(false);
  });
});
