import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { RoboMetlife } from './RoboMetlife';

afterEach(() => vi.restoreAllMocks());

it('confere o pedido pelo CRM sem oferecer envio e apresenta pendências', async () => {
  const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({
    homologacao: 'pendente', envio_real_habilitado: false, versao_fonte: '0'.repeat(64),
    campos_mapeados: ['PJ_cnpj'], pendencias: [{ campo: 'controladores', codigo: 'limite_controladores' }],
    bloqueios: ['homologacao_pendente'],
  })));
  render(<RoboMetlife pedidoId="pedido-ficticio" onUnauthorized={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: 'Conferir dados MetLife' }));
  expect(await screen.findByText(/Controladores e PEP/)).toBeInTheDocument();
  expect(fetch.mock.calls[0]?.[0]).toContain('/cadastros/pedidos/pedido-ficticio/metlife/conferencia');
  expect(screen.queryByRole('button', { name: /Enviar/ })).not.toBeInTheDocument();
});

it('limpa sessão vencida e permite tentar novamente após falha', async () => {
  const sair = vi.fn();
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}', { status: 401 }));
  render(<RoboMetlife pedidoId="pedido-ficticio" onUnauthorized={sair} />);
  fireEvent.click(screen.getByRole('button', { name: 'Conferir dados MetLife' }));
  await vi.waitFor(() => expect(sair).toHaveBeenCalledOnce());
});


it('descarta conferência quando o pedido é recarregado', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({
    homologacao: 'pendente', envio_real_habilitado: false, versao_fonte: '0'.repeat(64),
    campos_mapeados: ['PJ_cnpj'], pendencias: [], bloqueios: ['homologacao_pendente'],
  })));
  const props = { pedidoId: 'pedido-ficticio', onUnauthorized: vi.fn(), revisao: 0 };
  const tela = render(<RoboMetlife {...props} />);
  fireEvent.click(screen.getByRole('button', { name: 'Conferir dados MetLife' }));
  expect(await screen.findByText(/1 campos do pedido/)).toBeInTheDocument();
  tela.rerender(<RoboMetlife {...props} revisao={1} />);
  expect(screen.queryByText(/1 campos do pedido/)).not.toBeInTheDocument();
});
