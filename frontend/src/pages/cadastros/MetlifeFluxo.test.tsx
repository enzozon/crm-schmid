import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { MetlifeFluxo } from './MetlifeFluxo';

const props = { parId: 'aaaaaaaa-0000-4000-8000-000000000001', documentos: [], gestor: true, onUnauthorized: vi.fn() };
const estado = { fonte: '0'.repeat(64), acoes: [], preparo: null, pendencias: [] };
const resposta = (data: unknown) => new Response(JSON.stringify(data));
afterEach(() => vi.restoreAllMocks());

it('prepara pela fila comum e bloqueia as três ações externas', async () => {
  const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => resposta(estado));
  render(<MetlifeFluxo {...props} />);
  expect(screen.getByRole('button', { name: 'Gerar formulário/PDF' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Enviar documentos MetLife' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Consultar cadastro MetLife' })).toBeDisabled();
  await waitFor(() => expect(fetch).toHaveBeenCalled());
  fireEvent.click(screen.getByRole('button', { name: 'Preparar MetLife na fila' }));
  await waitFor(() => expect(fetch.mock.calls.some(([url, init]) => String(url).endsWith('/robo') && init?.method === 'POST')).toBe(true));
});

it('administrativo não recebe controles pessoais, assinatura ou download', async () => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => resposta({ ...estado, acoes: [{ id: 'job-ficticio', acao: 'rascunho_provisionamento', situacao: 'concluida', motivo: null, resultado: { arquivo_tipo: 'eml' } }] }));
  render(<MetlifeFluxo {...props} gestor={false} />);
  await waitFor(() => expect(screen.getByLabelText('Histórico de ações MetLife')).toHaveTextContent('Concluída'));
  expect(screen.queryByRole('button', { name: 'Dados específicos MetLife' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Conferir assinaturas' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Baixar artefato MetLife' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Validar documentos' })).toBeInTheDocument();
});

it('salva complementos com versão, sem identidade ou ator fornecidos pelo navegador', async () => {
  const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async url => resposta(String(url).endsWith('/dados') ? { versao: 3, dados: {} } : estado));
  render(<MetlifeFluxo {...props} />);
  fireEvent.click(screen.getByRole('button', { name: 'Dados específicos MetLife' }));
  const banco = await screen.findByLabelText('Banco');
  fireEvent.change(banco, { target: { value: 'Banco Fictício' } });
  fireEvent.click(screen.getByRole('button', { name: 'Salvar dados MetLife' }));
  await waitFor(() => expect(fetch.mock.calls.some(([, init]) => init?.method === 'PUT')).toBe(true));
  const escrita = fetch.mock.calls.find(([, init]) => init?.method === 'PUT');
  expect(JSON.parse(String(escrita?.[1]?.body))).toEqual({ versao: 3, dados: { dados_pj: { PJ_banco: 'Banco Fictício' }, controladores: [], optou_contribuicao_sindical: null } });
});
