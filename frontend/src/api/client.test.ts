import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiFetch, criarConvite, reemitirConvite } from './client';

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('api/client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('preenche ApiError.detail com detail.codigo e ApiError.dominio com detail.dominio', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      jsonResponse(
        { detail: { codigo: 'dominio_nao_permitido', dominio: 'corretora.exemplo.test' } },
        422,
      ),
    );

    let erro: unknown;
    try {
      await criarConvite({
        nome: 'Fulano Externo',
        email: 'fulano@externo.test',
        papel: 'comercial',
      });
    } catch (e) {
      erro = e;
    }

    expect(erro).toBeInstanceOf(ApiError);
    const apiError = erro as ApiError;
    expect(apiError.status).toBe(422);
    expect(apiError.detail).toBe('dominio_nao_permitido');
    expect(apiError.message).toBe('dominio_nao_permitido');
    expect(apiError.dominio).toBe('corretora.exemplo.test');
    expect(apiError.campo).toBeUndefined();
  });

  it('mantém dominio undefined quando detail é string ou não traz dominio string', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ detail: 'dominio_nao_permitido' }, 422))
      .mockResolvedValueOnce(
        jsonResponse({ detail: { codigo: 'dominio_nao_permitido', dominio: 123 } }, 422),
      );

    await expect(reemitirConvite('u-1')).rejects.toMatchObject({
      name: 'ApiError',
      status: 422,
      detail: 'dominio_nao_permitido',
      dominio: undefined,
    });

    await expect(apiFetch('/usuarios/convites', { method: 'POST' })).rejects.toMatchObject({
      name: 'ApiError',
      status: 422,
      detail: 'dominio_nao_permitido',
      dominio: undefined,
    });
  });

  it('preserva leitura de campo em 422 e detail.code/message', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        jsonResponse({ detail: { campo: 'email', message: 'E-mail inválido' } }, 422),
      )
      .mockResolvedValueOnce(
        jsonResponse({ detail: [{ loc: ['body', 'nome'], msg: 'Value error, obrigatório' }] }, 422),
      );

    await expect(apiFetch('/teste', { method: 'POST' })).rejects.toMatchObject({
      name: 'ApiError',
      status: 422,
      detail: 'E-mail inválido',
      campo: 'email',
      dominio: undefined,
    });

    await expect(apiFetch('/teste', { method: 'POST' })).rejects.toMatchObject({
      name: 'ApiError',
      status: 422,
      detail: 'obrigatório',
      campo: 'nome',
      dominio: undefined,
    });
  });

  it('422 em item de lista traz a linha, não só o nome do campo', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      jsonResponse({ detail: [{ loc: ['body', 'socios', 1, 'cpf'], msg: 'inválido' }] }, 422),
    );
    await expect(apiFetch('/teste', { method: 'PUT' })).rejects.toMatchObject({ campo: 'socios.1.cpf' });
  });

  it('lê codigo no topo do JSON quando não há detail (ex.: 409 de transição/trava)', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      jsonResponse({ codigo: 'sem_aceite' }, 409),
    );
    await expect(apiFetch('/teste', { method: 'POST' })).rejects.toMatchObject({
      status: 409,
      detail: 'sem_aceite',
    });
  });
});
