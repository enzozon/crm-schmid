import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { BotaoPottencial } from './BotaoPottencial';

const ID_EXTENSAO = 'ldolblhdnmeiifiooepdakhaejpolebg';
const FICHA = { formato: 'pottencial-ficha-1', passo1: { partnerName: 'CORRETORA FICTICIA' } };
const PAR = 'aaaaaaaa-0000-4000-8000-000000000001';

function extensao(respostas: Record<string, unknown> | null) {
  const runtime = {
    lastError: undefined as unknown,
    sendMessage: vi.fn((_id: string, m: { tipo: string }, responder: (r: unknown) => void) => {
      runtime.lastError = respostas ? undefined : { message: 'sem extensão' };
      responder(respostas?.[m.tipo]);
    }),
  };
  vi.stubGlobal('chrome', { runtime });
  return runtime.sendMessage;
}

function api(status: number, corpo: unknown) {
  return vi
    .spyOn(globalThis, 'fetch')
    .mockImplementation(async () => new Response(JSON.stringify(corpo), { status }));
}

function clicar(onUnauthorized = vi.fn()) {
  render(<BotaoPottencial parId={PAR} onUnauthorized={onUnauthorized} />);
  fireEvent.click(screen.getByRole('button', { name: 'Cadastrar na Pottencial' }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const PRONTA = { formato: { formato: 'pottencial-ficha-1' }, preencher: { ok: true } };

it('manda a ficha para a extensão', async () => {
  const enviar = extensao(PRONTA);
  const fetch = api(200, FICHA);
  clicar();
  expect(await screen.findByRole('status')).toHaveTextContent('Pottencial aberta em outra aba');
  expect(String(fetch.mock.calls[0]?.[0])).toContain(`/cadastros/pares/${PAR}/pottencial`);
  expect(fetch.mock.calls[0]?.[1]?.method).toBe('POST');
  expect(enviar.mock.calls.map(([id]) => id)).toEqual([ID_EXTENSAO, ID_EXTENSAO]);
  expect(enviar.mock.calls.at(-1)?.[1]).toEqual({ tipo: 'preencher', ficha: FICHA });
});

it.each([
  ['fora do Chrome', () => vi.stubGlobal('chrome', undefined)],
  ['sem a extensão', () => extensao(null)],
  ['com a extensão antiga', () => extensao({ formato: { formato: 'outro' } })],
])('%s, avisa e não lê os dados', async (_caso, preparar) => {
  preparar();
  const fetch = api(200, FICHA);
  clicar();
  expect(await screen.findByRole('alert')).toHaveTextContent('extensão da Schmid não está');
  expect(fetch).not.toHaveBeenCalled();
});

it.each([
  [409, { detail: 'sem_aceite' }, 'ainda não deu o aceite'],
  [409, { detail: 'sem_responsavel' }, 'Falta o sócio responsável'],
  [422, { detail: { campo: 'responsavel_celular' } }, 'celular do sócio responsável'],
  [500, {}, 'Tente de novo'],
])('erro %i explica o que fazer', async (status, corpo, texto) => {
  const enviar = extensao(PRONTA);
  api(status, corpo);
  clicar();
  expect(await screen.findByRole('alert')).toHaveTextContent(texto);
  expect(enviar).toHaveBeenCalledTimes(1); // só a pergunta do formato
});

it('sessão vencida volta para o login', async () => {
  extensao(PRONTA);
  api(401, {});
  const sair = vi.fn();
  clicar(sair);
  await waitFor(() => expect(sair).toHaveBeenCalled());
});
