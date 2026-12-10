import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

// Só dados fictícios (spec 021b).
const EU = { id: 'u-2', nome: 'Comercial Teste', email: 'comercial@exemplo.test', papel: 'comercial' };
const PREVIA = 'eeeeeeee-0000-4000-8000-000000000001';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const VIG_ACUMULADO = {
  id: 'ffffffff-0000-4000-8000-000000000001',
  tipo: 'acumulado',
  usuario_id: 'u-2',
  seguradora_codigo: 'excelsior',
  produto: null,
  active_from: '2026-12-01',
  active_until: null,
  criado_por: 'u-1',
  criado_em: '2026-12-01T12:00:00Z',
  encerrado_por: null,
  encerrado_em: null,
};

function abrir(codigo: string | null, vigencias: unknown[] = [VIG_ACUMULADO]) {
  window.history.replaceState(null, '', '/metas/importar');
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.endsWith('/auth/me')) return json(EU);
    if (url.endsWith('/metas/configuracao'))
      return json({
        editor: false,
        codigo_comercial: codigo,
        pessoas: [],
        seguradoras: [
          { codigo: 'excelsior', nome: 'Excelsior' },
          { codigo: 'outra', nome: 'Outra Seguradora' },
        ],
        vigencias,
        aliases: [],
        datas: [],
      });
    if (url.endsWith('/metas/importacoes') || url.endsWith('/metas/acumulados'))
      return json({ id: PREVIA, novos: 2, alterados: 1, iguais: 0 });
    if (url.endsWith(`/metas/importacoes/${PREVIA}/confirmar`) && init?.method === 'POST')
      return json({ novos: 2, alterados: 1, iguais: 0 });
    return json([]);
  });
  render(<App />);
  return spy;
}

describe('Importar vendas (spec 021b)', () => {
  afterEach(() => vi.restoreAllMocks());

  it('sem código comercial mostra acesso restrito', async () => {
    abrir(null);
    expect(await screen.findByText('Só quem tem código comercial')).toBeInTheDocument();
  });

  it('envia o arquivo em multipart, mostra a prévia e confirma', async () => {
    const spy = abrir('C01');
    const arquivo = new File(['data;seguradora;comercial;id_venda;valor\n'], 'vendas.csv', { type: 'text/csv' });
    fireEvent.change(await screen.findByLabelText('Arquivo'), { target: { files: [arquivo] } });
    fireEvent.change(screen.getByLabelText('Coluna de valor'), { target: { value: 'Prêmio' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gerar prévia' }));

    expect(await screen.findByText(/2 novas, 1 alteradas, 0 iguais/)).toBeInTheDocument();
    const envio = spy.mock.calls.find(([u]) => String(u).endsWith('/metas/importacoes'));
    const corpo = envio?.[1]?.body as FormData;
    expect(corpo).toBeInstanceOf(FormData);
    expect((corpo.get('arquivo') as File).name).toBe('vendas.csv');
    expect(corpo.get('cabecalho')).toBe('1');
    expect(JSON.parse(String(corpo.get('colunas')))).toEqual({ valor: 'Prêmio' });
    expect((envio?.[1]?.headers as Record<string, string>)['Content-Type']).toBeUndefined();

    fireEvent.click(screen.getByRole('button', { name: 'Confirmar importação' }));
    expect(await screen.findByText('Importação confirmada: 2 novas, 1 alteradas, 0 iguais.')).toBeInTheDocument();
  });

  it('acumulado manual valida as linhas e envia os produtos como texto', async () => {
    const spy = abrir('C01');
    const select = await screen.findByLabelText('Seguradora do acumulado');
    expect(within(select).queryByRole('option', { name: 'Outra Seguradora' })).not.toBeInTheDocument();
    fireEvent.change(select, { target: { value: 'excelsior' } });
    fireEvent.change(screen.getByLabelText('Data do corte'), { target: { value: '2026-12-09' } });
    const produtos = screen.getByLabelText('Produtos (um por linha: produto;valor)');
    fireEvent.change(produtos, { target: { value: 'Auto sem valor' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gerar prévia do acumulado' }));
    expect(await screen.findByText(/Use "produto;valor"/)).toBeInTheDocument();

    fireEvent.change(produtos, { target: { value: 'Auto;1.500,00\nVida;-200,00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gerar prévia do acumulado' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith('/metas/acumulados'))).toBe(true));
    const envio = spy.mock.calls.find(([u]) => String(u).endsWith('/metas/acumulados'));
    expect(JSON.parse(String(envio?.[1]?.body))).toEqual({
      data: '2026-12-09',
      seguradora: 'excelsior',
      produtos: { Auto: '1.500,00', Vida: '-200,00' },
      origem: 'manual',
      total_mapa: null,
    });
  });

  it('sem vigência de acumulado não lista seguradoras e avisa', async () => {
    const spy = abrir('C01', [{ ...VIG_ACUMULADO, usuario_id: 'u-3' }]);
    const select = await screen.findByLabelText('Seguradora do acumulado');
    expect(within(select).getAllByRole('option')).toHaveLength(1);
    expect(screen.getByText(/Nenhuma seguradora com acumulado habilitado/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Produtos (um por linha: produto;valor)'), { target: { value: 'Auto;1,00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gerar prévia do acumulado' }));
    expect(await screen.findByText('Escolha uma seguradora com acumulado habilitado na data do corte.')).toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).endsWith('/metas/acumulados'))).toBe(false);
  });
});
