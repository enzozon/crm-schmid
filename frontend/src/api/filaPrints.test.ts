import { expect, it, vi } from 'vitest';
import { naFilaDePrints } from './filaPrints';

it('carrega no máximo 4 prints por vez, segue após falha e pula os cancelados', async () => {
  let ativos = 0;
  let pico = 0;
  const tarefa = async () => {
    ativos += 1;
    pico = Math.max(pico, ativos);
    await new Promise((r) => setTimeout(r, 1));
    ativos -= 1;
  };
  const falha = naFilaDePrints(() => Promise.reject(new Error('503')));
  const todos = Array.from({ length: 20 }, () => naFilaDePrints(tarefa));
  const controller = new AbortController();
  const cancelada = vi.fn(tarefa);
  const pulada = naFilaDePrints(cancelada, controller.signal);
  controller.abort();

  await expect(falha).rejects.toThrow('503');
  await expect(pulada).rejects.toThrow();
  await Promise.all(todos);
  expect(pico).toBe(4);
  expect(cancelada).not.toHaveBeenCalled();
});
