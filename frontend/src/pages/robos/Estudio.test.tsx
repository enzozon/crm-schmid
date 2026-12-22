import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SEGURADORAS, type Cartao, type NomeRobo } from './api';
import { ApiDeTeste, iso, itemFila, json, rodada } from './apiDeTeste';
import type { CenaRobos, OpcoesCena } from './cena3d';
import { NOME } from './robosUtils';

// Estúdio 3D (spec 037). A cena é simulada aqui; cena3d.test.ts cobre a de verdade.
const cenas: { opcoes: OpcoesCena; cena: { [K in keyof CenaRobos]: ReturnType<typeof vi.fn> } }[] = [];
let falharCena = false;
vi.mock('./cena3d', () => ({
  criarCena: (_alvo: HTMLElement, opcoes: OpcoesCena) => {
    if (falharCena) throw new Error('sem WebGL');
    const cena = { atualizar: vi.fn(), focar: vi.fn(), descartar: vi.fn() };
    cenas.push({ opcoes, cena });
    return cena;
  },
}));

let api: ApiDeTeste;

function mudar(robo: NomeRobo, extra: Partial<Cartao>) {
  api.cartoes = api.cartoes.map((c) =>
    (c as Cartao).robo === robo ? { ...(c as Cartao), ...extra } : c,
  );
}

const robo = async (nome: string) =>
  (await screen.findByRole('button', { name: `Abrir ficha de ${nome}` })).closest('li')!;
const abrirFicha = async (nome: string) => {
  fireEvent.click(await screen.findByRole('button', { name: `Abrir ficha de ${nome}` }));
  return screen.findByRole('dialog', { name: nome });
};
const numeros = (dentro: HTMLElement) =>
  within(within(dentro).getByRole('group', { name: /Pedidos por etapa/ }))
    .getAllByRole('link')
    .map((l) => Number(/\d+/.exec(l.textContent ?? '')?.[0]));

async function com3d() {
  vi.stubGlobal('WebGL2RenderingContext', class {});
}
/** A cena do grupo Cadastro (com Canário e backup no palco de trás). */
async function cenaPronta() {
  const doCadastro = () => cenas.filter((c) => c.opcoes.seguradoras?.includes('excelsior')).at(-1);
  await waitFor(() => expect(doCadastro()).toBeDefined());
  return doCadastro()!;
}

beforeEach(() => {
  api = new ApiDeTeste();
  cenas.length = 0;
  falharCena = false;
  mudar('excelsior', { etapas: { falta_dado: 4, pronto: 2, previa: 1, esperando: 5 } });
  mudar('suhai', { etapas: { falta_dado: 0, pronto: 3, previa: 0, esperando: 1 } });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Alternador e números', () => {
  it('Painel e Estúdio mostram os mesmos números para a mesma resposta; /robos abre no Painel', async () => {
    api.montar('gestor', '/robos');
    const noPainel: Record<string, number[]> = {};
    for (const r of SEGURADORAS) {
      const titulo = await screen.findByRole('heading', { name: NOME[r], level: 3 });
      noPainel[r] = numeros(titulo.closest('article')!);
    }
    expect(noPainel.excelsior).toEqual([4, 2, 1, 5]);
    const alternador = screen.getByRole('navigation', { name: 'Visão dos robôs' });
    expect(within(alternador).getByRole('link', { name: 'Painel' })).toHaveAttribute('aria-current', 'page');

    fireEvent.click(within(alternador).getByRole('link', { name: 'Estúdio 3D' }));
    expect(window.location.pathname).toBe('/robos/estudio');
    for (const r of SEGURADORAS) expect(numeros(await robo(NOME[r]))).toEqual(noPainel[r]);
    expect(
      within(screen.getByRole('navigation', { name: 'Visão dos robôs' })).getByRole('link', { name: 'Estúdio 3D' }),
    ).toHaveAttribute('aria-current', 'page');

    // o total por etapa é a soma dos robôs
    const totais = screen.getByRole('navigation', { name: 'Total de pedidos por etapa' });
    expect(within(totais).getAllByRole('link').map((l) => Number(/\d+/.exec(l.textContent!)![0]))).toEqual([4, 5, 1, 6]);
  });

  it('clicar na etapa do Estúdio abre o pipeline certo e o voltar retorna ao Estúdio', async () => {
    api.montar('gestor', '/robos/estudio');
    fireEvent.click(within(await robo('Suhai')).getByRole('link', { name: /3\s*Pronto/ }));
    expect(window.location.pathname + window.location.search).toBe('/robos/pedidos?robo=suhai&etapa=pronto');
    expect(await screen.findByRole('link', { name: 'Voltar para o Estúdio 3D' })).toHaveAttribute('href', '/robos/estudio');
    act(() => window.history.back());
    expect(await robo('Suhai')).toBeInTheDocument();
  });
});

describe('Estado por texto', () => {
  it('diz o estado e o que cada robô faz agora', async () => {
    api.filas.excelsior = [itemFila({ par_id: 'a', situacao: 'rodando', corretora: 'Corretora Alfa' })];
    mudar('mapfre', { pausado_motivo: 'Seguradora fechou cadastros.' });
    mudar('bradesco_cadastro', { estado: 'parado' });
    mudar('canario', { estado: 'com_erro', ultimo_erro: { codigo: 'segunda_etapa_nao_abriu', em: iso(5), resolvida: false } });
    api.montar('gestor', '/robos/estudio');
    const exc = await robo('Excelsior');
    expect(exc).toHaveTextContent('Rodando');
    expect(exc).toHaveTextContent('Preenchendo a prévia de Corretora Alfa');
    expect(await robo('MAPFRE')).toHaveTextContent(/Disparo pausado.*Seguradora fechou cadastros\./);
    expect(await robo('Bradesco')).toHaveTextContent(/Parado.*Parou de dar sinal/);
    expect(await robo('Suhai')).toHaveTextContent(/No ar.*3 pedidos prontos para disparar/);
    expect(await robo('Teste diário')).toHaveTextContent(/Falhou.*Segunda etapa não abriu/);
    expect(await robo('Cópia de segurança')).toHaveTextContent(/No ar.*Próxima/);
  });

  it('robô sem etapas avisa e mostra Tentar de novo; os outros seguem', async () => {
    api.falhas['/robos/suhai/rodadas'] = 500;
    mudar('mapfre', { etapas: null });
    api.montar('gestor', '/robos/estudio');
    expect(await robo('MAPFRE')).toHaveTextContent('Etapas indisponíveis');
    const alerta = screen.getByRole('alert');
    expect(alerta).toHaveTextContent('Suhai, MAPFRE');
    expect(numeros(await robo('Excelsior'))).toEqual([4, 2, 1, 5]);
    delete api.falhas['/robos/suhai/rodadas'];
    mudar('mapfre', { etapas: { falta_dado: 0, pronto: 0, previa: 0, esperando: 0 } });
    fireEvent.click(within(alerta).getByRole('button', { name: 'Tentar de novo' }));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
  });

  it('erro geral mostra Tentar de novo', async () => {
    api.falhas['/robos'] = 500;
    api.montar('gestor', '/robos/estudio');
    expect(await screen.findByText('Não foi possível carregar os robôs.')).toBeInTheDocument();
    delete api.falhas['/robos'];
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }));
    expect(await robo('Excelsior')).toBeInTheDocument();
  });

  it('papel comercial vê acesso restrito', async () => {
    api.montar('comercial', '/robos/estudio');
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
  });
});

describe('Ficha (sem WebGL, todas as ações continuam)', () => {
  it('traz tudo do cartão, as 3 últimas rodadas e os botões; Esc fecha e devolve o foco', async () => {
    api.rodadas.excelsior = [1, 2, 3, 4].map((n) => rodada({ id: `r-${n}`, terminada_em: iso(n * 60) }));
    mudar('excelsior', {
      envio_real: true,
      sete_dias: { preparados: 9, enviados: 3, falhas: 2 },
      ultimo_erro: { codigo: 'banco_nao_encontrado', em: iso(15), resolvida: false },
    });
    api.montar('gestor', '/robos/estudio');
    const ficha = await abrirFicha('Excelsior');
    await waitFor(() => expect(ficha).toHaveFocus());
    expect(cenas).toHaveLength(0);
    for (const texto of ['No ar', 'Envio real ativo', 'Versão bb65b70, de 15/12', 'Ajuste o banco do pedido.']) {
      expect(within(ficha).getByText(texto)).toBeInTheDocument();
    }
    expect(within(ficha).getByText(/9 preparados · 3 enviados · 2 falhas/)).toBeInTheDocument();
    expect(numeros(ficha)).toEqual([4, 2, 1, 5]);
    expect(within(within(ficha).getByRole('list', { name: 'Últimas rodadas' })).getAllByRole('listitem')).toHaveLength(3);
    expect(within(ficha).getByRole('link', { name: 'Ver pedidos de Excelsior' })).toHaveAttribute(
      'href',
      '/robos/pedidos?robo=excelsior&etapa=falta_dado',
    );
    expect(within(ficha).getByRole('link', { name: 'Ver robô Excelsior' })).toHaveAttribute('href', '/robos/excelsior');

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByRole('button', { name: 'Abrir ficha de Excelsior' })).toHaveFocus();
  });

  it('Disparar abre a janela que já existe; o Esc dela não fecha a ficha', async () => {
    api.filas.suhai = [itemFila({ par_id: 'p-1' })];
    api.montar('gestor', '/robos/estudio');
    const ficha = await abrirFicha('Suhai');
    fireEvent.click(within(ficha).getByRole('button', { name: 'Disparar Suhai' }));
    await screen.findByRole('dialog', { name: 'Disparar Suhai' });
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Disparar Suhai' })).toBeNull());
    expect(screen.getByRole('dialog', { name: 'Suhai' })).toBeInTheDocument();

    fireEvent.click(within(ficha).getByRole('button', { name: 'Disparar Suhai' }));
    const janela = await screen.findByRole('dialog', { name: 'Disparar Suhai' });
    fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar disparo (1)' }));
    await waitFor(() => expect(api.disparos()).toEqual([{ robo: 'suhai', parIds: ['p-1'] }]));
  });

  it('rotina dispara direto, como na página dela, e não tem pedidos', async () => {
    api.disparar = () => json({ disparados: 1, ignorados: [] }, 202);
    api.montar('gestor', '/robos/estudio');
    const ficha = await abrirFicha('Teste diário');
    expect(within(ficha).queryByRole('link', { name: /Ver pedidos/ })).toBeNull();
    fireEvent.click(within(ficha).getByRole('button', { name: 'Disparar Teste diário' }));
    await waitFor(() => expect(api.disparos()).toEqual([{ robo: 'canario', parIds: null }]));
  });
});

describe('Cena 3D', () => {
  it('é complemento (aria-hidden), recebe a pose de cada robô e é descartada ao sair', async () => {
    await com3d();
    api.filas.excelsior = [itemFila({ par_id: 'a', situacao: 'rodando' })];
    mudar('mapfre', { pausado_motivo: 'Fechada.' });
    mudar('bradesco_cadastro', { estado: 'parado' });
    api.montar('gestor', '/robos/estudio');
    const { cena, opcoes } = await cenaPronta();
    await waitFor(() =>
      expect(cena.atualizar).toHaveBeenLastCalledWith(
        expect.objectContaining({
          excelsior: 'trabalhando',
          suhai: 'ativo',
          mapfre: 'pausado',
          bradesco_cadastro: 'parado',
          canario: 'ativo',
        }),
      ),
    );
    expect(opcoes.calmo).toBe(false);
    expect(document.querySelector('.est-cena')).toHaveAttribute('aria-hidden', 'true');

    fireEvent.click(
      within(screen.getByRole('navigation', { name: 'Visão dos robôs' })).getByRole('link', { name: 'Painel' }),
    );
    await screen.findByRole('heading', { name: 'Excelsior', level: 3 });
    expect(cena.descartar).toHaveBeenCalledTimes(1);
  });

  it('clicar no robô desenhado aproxima a câmera e abre a ficha; clicar no vazio fecha', async () => {
    await com3d();
    api.montar('gestor', '/robos/estudio');
    const { cena, opcoes } = await cenaPronta();
    act(() => opcoes.aoClicar('suhai'));
    expect(await screen.findByRole('dialog', { name: 'Suhai' })).toBeInTheDocument();
    expect(cena.focar).toHaveBeenLastCalledWith('suhai');
    act(() => opcoes.aoClicar(null));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(cena.focar).toHaveBeenLastCalledWith(null);
  });

  it('só Esc e o botão Fechar devolvem o foco ao robô; o clique no vazio não', async () => {
    await com3d();
    api.montar('gestor', '/robos/estudio');
    const { opcoes } = await cenaPronta();
    const abrir = await screen.findByRole('button', { name: 'Abrir ficha de Suhai' });
    const alternador = screen.getByRole('navigation', { name: 'Visão dos robôs' });
    const outro = within(alternador).getByRole('link', { name: 'Painel' });
    act(() => opcoes.aoClicar('suhai'));
    await screen.findByRole('dialog', { name: 'Suhai' });
    outro.focus();
    act(() => opcoes.aoClicar(null));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(abrir).not.toHaveFocus();
    expect(outro).toHaveFocus();

    fireEvent.click(abrir);
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Suhai' })).getByRole('button', { name: 'Fechar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(abrir).toHaveFocus();

    fireEvent.click(abrir);
    await screen.findByRole('dialog', { name: 'Suhai' });
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(abrir).toHaveFocus();
  });

  it('uma nova consulta com as mesmas poses não redesenha a cena com movimento reduzido', async () => {
    await com3d();
    vi.stubGlobal('matchMedia', (consulta: string) => ({
      matches: consulta === '(prefers-reduced-motion: reduce)',
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    api.falhas['/robos/suhai/rodadas'] = 500;
    api.montar('gestor', '/robos/estudio');
    const { cena, opcoes } = await cenaPronta();
    expect(opcoes.calmo).toBe(true);
    await waitFor(() => expect(cena.atualizar).toHaveBeenCalled());
    const antes = cena.atualizar.mock.calls.length;
    delete api.falhas['/robos/suhai/rodadas'];
    mudar('suhai', { etapas: { falta_dado: 1, pronto: 4, previa: 2, esperando: 1 } });
    fireEvent.click(await screen.findByRole('button', { name: 'Tentar de novo' }));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    expect(numeros(await robo('Suhai'))).toEqual([1, 4, 2, 1]);
    expect(cena.atualizar).toHaveBeenCalledTimes(antes);
  });

  it.each(['ao criar', 'no meio do uso'])('erro no 3D %s deixa a lista com a mesma informação', async (quando) => {
    await com3d();
    falharCena = quando === 'ao criar';
    api.montar('gestor', '/robos/estudio');
    if (!falharCena) {
      const { opcoes, cena } = await cenaPronta();
      act(() => opcoes.aoFalhar());
      expect(cena.descartar).toHaveBeenCalledTimes(1);
    }
    expect(await screen.findByText(/não abriu o 3D/)).toBeInTheDocument();
    expect(numeros(await robo('Excelsior'))).toEqual([4, 2, 1, 5]);
    expect(await abrirFicha('Excelsior')).toBeInTheDocument();
  });

  it('com movimento reduzido a cena nasce parada', async () => {
    await com3d();
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query.includes('reduce'),
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    api.montar('gestor', '/robos/estudio');
    expect((await cenaPronta()).opcoes.calmo).toBe(true);
  });
});
