import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { hojeSP } from './api';

// Só dados fictícios (spec 021c).
const EU = { id: 'u-1', nome: 'Titular Teste', email: 'titular@exemplo.test', papel: 'comercial' };
const COLEGA = 'u-2';
const JORNADA_ID = 'aaaaaaaa-0000-4000-8000-000000000001';
const FECH_ID = 'bbbbbbbb-0000-4000-8000-000000000001';
const HOJE = hojeSP();

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const jornada = (extra: Record<string, unknown> = {}) => ({
  id: JORNADA_ID,
  membro_id: EU.id,
  data_trabalho: HOJE,
  entrada_em: `${HOJE}T11:00:00Z`,
  almoco_saida_em: null,
  almoco_volta_em: null,
  saida_em: null,
  versao: 3,
  origem: 'batida',
  justificativa: null,
  aberta: true,
  estourada: false,
  segundos: null,
  ...extra,
});

const fechamento = {
  id: FECH_ID,
  membro_id: EU.id,
  competencia: '2026-11-01',
  revisao: 1,
  origem: 'crm',
  documento: {},
  segundos_trabalhados: 36000,
  saldo_semanal_segundos: -3600,
  solicitado_em: '2026-12-02T12:00:00Z',
  assinado_por: null,
  assinado_em: null,
  reaberto_em: null,
  vigente: true,
};

interface Opcoes {
  editor?: boolean;
  participantes?: () => Response;
  jornadas?: unknown[];
  semBatida?: { data: string; decisao: string | null; motivo: string | null }[];
  pendentes?: number;
}

function mockApi({ editor = false, participantes, jornadas = [jornada()], semBatida = [], pendentes = 0 }: Opcoes) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = init?.method ?? 'GET';
    if (url.endsWith('/auth/me')) return json(EU);
    if (url.endsWith('/metas/configuracao')) {
      return editor ? json({ editor: true, codigo_comercial: null, pessoas: [], seguradoras: [], vigencias: [], aliases: [], datas: [] }) : json({ detail: 'Sem acesso' }, 403);
    }
    if (url.endsWith('/ponto/participantes')) {
      if (participantes) return participantes();
      const eu = { membro_id: EU.id, nome: EU.nome, active_from: '2026-12-01', active_until: null, ativo: true, pendentes: 0, a_justificar: 0 };
      const colega = { membro_id: COLEGA, nome: 'Colega Teste', active_from: '2026-12-01', active_until: null, ativo: true, pendentes: 1, a_justificar: 2 };
      return json(editor ? [eu, colega] : [eu]);
    }
    if (url.includes('/ponto/presenca')) return json({ membro_id: EU.id, jornadas, referencias: [], pendentes });
    if (url.includes('/ponto/banco')) {
      return json({
        membro_id: EU.id,
        saldo_atual: -7200,
        a_justificar: semBatida.filter((d) => d.decisao === null).length,
        sem_batida: semBatida,
        semanas: [{ semana: '2026-11-23', fim: '2026-11-29', trabalhado: 0, esperado: 0, delta: 0, saldo_abertura: 0, saldo_final: 0, dias: [] }, { semana: '2026-11-30', fim: '2026-12-06', trabalhado: 108000, esperado: 120960, delta: -12960, saldo_abertura: 0, saldo_final: -12960, dias: [] }],
      });
    }
    if (url.endsWith('/ponto/jornadas-longas')) {
      if (!editor) return json({ detail: 'proibido' }, 403);
      return json([{ id: 'l-1', membro_id: COLEGA, nome: 'Colega Teste', data_trabalho: '2026-12-10', entrada_em: '2026-12-10T09:00:00Z', saida_em: '2026-12-11T02:30:00Z' }]);
    }
    if (url.endsWith('/ponto/dias-sem-batida') && method === 'POST') return json({ data: '2026-12-15', decisao: 'falta', motivo: 'x' });
    if (url.includes('/ponto/fechamentos') && method === 'POST' && url.endsWith('/aceite')) {
      return json({ ...fechamento, assinado_por: EU.id, assinado_em: '2026-12-10T12:00:00Z' });
    }
    if (url.includes('/ponto/fechamentos')) return json([fechamento]);
    if (url.endsWith('/ponto/marcacoes') && method === 'POST') return json(jornada({ versao: 4 }));
    if (url.endsWith('/ponto/correcoes') && method === 'POST') return json(jornada({ origem: 'correcao' }));
    return json([], 200);
  });
}

function abrir(caminho: string, opcoes: Opcoes = {}) {
  window.history.replaceState(null, '', caminho);
  const spy = mockApi(opcoes);
  render(<App />);
  return spy;
}

function corpoDe(spy: ReturnType<typeof mockApi>, fim: string): Record<string, unknown> | undefined {
  const chamada = spy.mock.calls.find(([u, i]) => String(u).endsWith(fim) && i?.method === 'POST');
  return chamada ? (JSON.parse(String(chamada[1]?.body)) as Record<string, unknown>) : undefined;
}

describe('Ponto (spec 021c)', () => {
  afterEach(() => vi.restoreAllMocks());

  it('titular vê o menu Ponto (sem Configuração), bate a próxima batida com confirmação e aceita o espelho', async () => {
    const spy = abrir('/ponto');
    const nav = await screen.findByRole('navigation', { name: 'Seções do sistema' });
    expect(await within(nav).findByRole('link', { name: 'Ponto' })).toHaveAttribute('aria-current', 'page');
    expect(within(nav).queryByRole('link', { name: 'Configuração' })).not.toBeInTheDocument();

    expect(await screen.findByText('Saldo atual:')).toBeInTheDocument();
    expect(screen.getByText('−2h00')).toBeInTheDocument();

    fireEvent.click(await screen.findByRole('button', { name: 'Bater saída para almoço' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    await waitFor(() => expect(corpoDe(spy, '/ponto/marcacoes')).toBeDefined());
    expect(corpoDe(spy, '/ponto/marcacoes')).toMatchObject({ acao: 'saida_almoco', versao_esperada: 3 });

    fireEvent.click(await screen.findByRole('button', { name: 'Aceitar' }));
    const dialogoAceite = await screen.findByRole('dialog');
    expect(within(dialogoAceite).getByText(/Confirmar aceite do espelho de 11\/2026/)).toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).endsWith(`/ponto/fechamentos/${FECH_ID}/aceite`))).toBe(false);
    fireEvent.click(within(dialogoAceite).getByRole('button', { name: 'Confirmar' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith(`/ponto/fechamentos/${FECH_ID}/aceite`))).toBe(true));
  });

  it('cancelar na confirmação do aceite do espelho não envia a requisição', async () => {
    const spy = abrir('/ponto');
    fireEvent.click(await screen.findByRole('button', { name: 'Aceitar' }));
    const dialogoAceite = await screen.findByRole('dialog');
    fireEvent.click(within(dialogoAceite).getByRole('button', { name: 'Cancelar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(spy.mock.calls.some(([u]) => String(u).endsWith(`/ponto/fechamentos/${FECH_ID}/aceite`))).toBe(false);
  });

  it('jornada estourada (> 16 h) mostra o alerta e bloqueia a batida do titular', async () => {
    abrir('/ponto', { jornadas: [jornada({ estourada: true })] });
    expect(await screen.findByText(/aberta há mais de 16 h/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Bater saída para almoço' })).toBeDisabled();
    const decisoes = screen.getByRole('region', { name: 'O que pede ação' });
    expect(within(decisoes).getByText(/^Jornada de .* sem saída$/)).toBeInTheDocument();
    expect(within(decisoes).getByText('Aguardando editor')).toBeInTheDocument();
  });

  it('o quadro de hoje mostra a semana mais recente, não a mais antiga', async () => {
    abrir('/ponto');
    expect(await screen.findByText(/Semana atual \(30\/11\/2026\)/)).toBeInTheDocument();
  });

  it('jornada sem saída de antes do período aparece em "O que pede ação"', async () => {
    abrir('/ponto', { pendentes: 1 });
    const decisoes = await screen.findByRole('region', { name: 'O que pede ação' });
    expect(within(decisoes).getByText('1 jornada antiga sem saída')).toBeInTheDocument();
    expect(within(decisoes).getByText(/fora do período mostrado/)).toBeInTheDocument();
  });

  it('sem participação (403): sem item de menu e a URL direta mostra sem acesso', async () => {
    abrir('/ponto', { participantes: () => json({ detail: 'proibido' }, 403) });
    expect(await screen.findByText('Sem acesso ao ponto')).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(nav).queryByRole('link', { name: 'Ponto' })).not.toBeInTheDocument();
  });

  it('editor vê Configuração no menu, escolhe participante e corrige jornada com justificativa', async () => {
    const spy = abrir('/ponto', { editor: true });
    const nav = await screen.findByRole('navigation', { name: 'Seções do sistema' });
    expect(await within(nav).findByRole('link', { name: 'Configuração' })).toBeInTheDocument();

    const seletor = await screen.findByRole('combobox', { name: 'Participante' });
    fireEvent.change(seletor, { target: { value: COLEGA } });
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes(`/ponto/presenca?membro_id=${COLEGA}`))).toBe(true));

    fireEvent.click(await screen.findByRole('button', { name: 'Corrigir' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.change(within(dialogo).getByLabelText('Saída (pode ser no dia seguinte)'), { target: { value: `${HOJE}T17:00` } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar' }));
    expect(await within(dialogo).findByText('Justificativa de 1 a 500 caracteres.')).toBeInTheDocument();
    fireEvent.change(within(dialogo).getByLabelText('Justificativa'), { target: { value: 'Esqueceu de bater' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(corpoDe(spy, '/ponto/correcoes')).toBeDefined());
    expect(corpoDe(spy, '/ponto/correcoes')).toMatchObject({
      membro_id: COLEGA,
      jornada_id: JORNADA_ID,
      versao_esperada: 3,
      saida_em: `${HOJE}T17:00:00-03:00`,
      justificativa: 'Esqueceu de bater',
    });
  });

  const SEM_BATIDA = [
    { data: '2026-12-14', decisao: 'abonado', motivo: 'Atestado' },
    { data: '2026-12-15', decisao: null, motivo: null },
  ];

  it('titular vê quantos dias estão a justificar, sem decidir nem ver o aviso de jornada longa', async () => {
    const spy = abrir('/ponto', { semBatida: SEM_BATIDA });
    expect(await screen.findByText('1 a justificar')).toBeInTheDocument();
    expect(screen.getByText('Atestado')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Decidir/ })).not.toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).endsWith('/ponto/jornadas-longas'))).toBe(false);
  });

  it('editor vê o aviso de jornada acima de 16 h e decide o dia sem batida com motivo', async () => {
    const spy = abrir('/ponto', { editor: true, semBatida: SEM_BATIDA });
    expect(await screen.findByText(/1 jornada\(s\) fechada\(s\) com mais de 16 h/)).toBeInTheDocument();
    expect(screen.getByText(/17h30/)).toBeInTheDocument();
    expect(await screen.findByRole('option', { name: /Colega Teste.*2 a justificar/ })).toBeInTheDocument();

    const antes = spy.mock.calls.filter(([u]) => String(u).includes('/ponto/participantes')).length;
    fireEvent.click(await screen.findByRole('button', { name: 'Decidir 15/12/2026' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.change(within(dialogo).getByLabelText('Decisão'), { target: { value: 'falta' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar' }));
    expect(await within(dialogo).findByText('Informe o motivo.')).toBeInTheDocument();
    fireEvent.change(within(dialogo).getByLabelText('Motivo'), { target: { value: 'Não avisou' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar' }));
    await waitFor(() =>
      expect(corpoDe(spy, '/ponto/dias-sem-batida')).toEqual({
        membro_id: EU.id,
        data: '2026-12-15',
        decisao: 'falta',
        motivo: 'Não avisou',
      }),
    );
    // Depois de decidir, a lista da equipe é relida e os dados não são buscados em dobro.
    const vezes = (trecho: string) => spy.mock.calls.filter(([u]) => String(u).includes(trecho)).length;
    await waitFor(() => expect(vezes('/ponto/banco')).toBe(2));
    expect(vezes('/ponto/participantes')).toBe(antes + 1);
  });

  it('editor vê "Lançar dia" uma única vez e "O que pede ação" não mistura a pessoa escolhida com outra da equipe', async () => {
    const spy = abrir('/ponto', { editor: true, semBatida: SEM_BATIDA });
    expect(await screen.findAllByRole('button', { name: 'Lançar dia' })).toHaveLength(1);

    const decisoes = screen.getByRole('region', { name: 'O que pede ação' });
    expect(within(decisoes).queryByText(/Colega Teste/)).not.toBeInTheDocument();
    expect(within(decisoes).queryByText(/17h30/)).not.toBeInTheDocument();

    const avisoEquipe = screen.getByRole('status');
    expect(within(avisoEquipe).getByText(/Colega Teste.*17h30/)).toBeInTheDocument();
    fireEvent.click(within(avisoEquipe).getByRole('button', { name: 'Ver Colega Teste' }));

    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes(`/ponto/presenca?membro_id=${COLEGA}`))).toBe(true));
    expect(await screen.findAllByRole('button', { name: 'Lançar dia' })).toHaveLength(1);
    const decisoesColega = screen.getByRole('region', { name: 'O que pede ação' });
    expect(within(decisoesColega).getByText(/1 jornada\(s\) fechada\(s\) com mais de 16 h/)).toBeInTheDocument();
    expect(within(decisoesColega).getByText(/17h30/)).toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('clicar na pessoa já escolhida em "Equipe no ponto" não prende a tela no carregamento', async () => {
    abrir('/ponto', { editor: true });
    fireEvent.change(await screen.findByRole('combobox', { name: 'Participante' }), { target: { value: COLEGA } });
    fireEvent.click(await screen.findByRole('button', { name: /^Colega Teste/, pressed: true }));
    expect(screen.queryByText('Carregando ponto…')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Colega Teste/, pressed: true })).toBeInTheDocument();
  });
});
