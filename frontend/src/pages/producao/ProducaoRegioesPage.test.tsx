import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { RegioesProducao } from '../../api/producao';
import { COMERCIAL_ME, GESTOR_ME, REFERENCIAS_ATIVAS } from '../../test/fixtures/producaoFixtures';

const responsavel = {
  id: 'r1',
  nome: 'Equipe Azul',
  realizado: 1500,
  n_corretores: 3,
  cor: '#338ced',
};
const corretor = {
  id: 'c1',
  nome: 'Alfa Fictícia',
  municipio: 'Vitória',
  codigo_ibge: null,
  microrregiao: 'Metropolitana',
  intermediaria: 'Vitória',
  lat: null,
  lng: null,
  responsavel_id: 'r1',
  responsavel_nome: responsavel.nome,
  cor: responsavel.cor,
  realizado: 1000,
  objetivo: 1250,
  pct_real_obj: 80,
  cresc: 12,
  alerta: null,
};
const corretores = [
  corretor,
  {
    ...corretor,
    id: 'c2',
    nome: 'Beta Fictícia',
    realizado: 500,
    cresc: -4,
    alerta: 'queda' as const,
  },
  {
    ...corretor,
    id: 'c3',
    nome: 'Gama Fictícia',
    realizado: 0,
    cresc: null,
    alerta: 'sem_producao' as const,
  },
];
const dados: RegioesProducao = {
  referencia: '2026-11-25',
  periodo: 'mes',
  produto: null,
  divisao: 'micro',
  escopo: 'grupo',
  kpis: {
    total: { valor: 1499.45, fonte: 'mapa_pdf' },
    variacao_mes_anterior: 5,
    corretores_ativos: 2,
    regiao_lider: 'Metropolitana',
    cresc_total: 8,
  },
  regioes: [
    {
      codigo: 'metropolitana',
      nome: 'Metropolitana',
      realizado: 1500,
      objetivo: 1250,
      pct_real_obj: 80,
      objetivo_cobertura: 0.67,
      cresc: 8,
      cobertura_cresc: { com_base: 2, total: 3 },
      n_corretores: 3,
      por_responsavel: [{ ...responsavel, responsavel_id: 'r1' }],
      top: corretores,
    },
  ],
  corretores,
  responsaveis: [responsavel],
  faixas: {
    fora_es: { realizado: 0, n_corretores: 0 },
    sem_localizacao: {
      nao_vinculado: 0,
      sem_municipio: 0,
      n_corretores: 0,
      cidades_nao_reconhecidas: [],
    },
    diferenca_nao_discriminada: -0.55,
  },
};

function abrir(
  resposta = dados,
  usuario: typeof GESTOR_ME | typeof COMERCIAL_ME = GESTOR_ME,
  falhas = 0,
) {
  window.history.replaceState(null, '', '/producao/regioes');
  const consultas: URL[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = new URL(String(input), window.location.origin);
    if (url.pathname.endsWith('/auth/me')) return Response.json(usuario);
    if (url.pathname.endsWith('/producao/referencias')) return Response.json(REFERENCIAS_ATIVAS);
    if (url.pathname.endsWith('/producao/regioes.xlsx')) {
      consultas.push(url);
      return new Response(null, { status: 500 });
    }
    if (url.pathname.endsWith('/producao/regioes')) {
      consultas.push(url);
      if (consultas.length <= falhas) return new Response(null, { status: 500 });
      if (url.searchParams.get('divisao') === 'intermediaria') {
        return Response.json({
          ...resposta,
          divisao: 'intermediaria',
          regioes: [{ ...dados.regioes[0], nome: 'Vitória', codigo: 'vitoria' }],
        });
      }
      return Response.json(resposta);
    }
    return new Response(null, { status: 404 });
  });
  render(<App />);
  return consultas;
}

describe('Produção por região', () => {
  afterEach(() => vi.restoreAllMocks());

  it('renderiza KPIs e regiões e expande o ranking', async () => {
    abrir();
    expect(await screen.findByText('R$ 1.499,45', {}, { timeout: 4000 })).toBeVisible();
    expect(screen.getByRole('link', { name: 'Regiões' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByText('-R$ 0,55')).toBeVisible();
    const botao = screen.getByRole('button', { name: /Metropolitana/ });
    expect(botao).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(botao);
    expect(within(screen.getByRole('table')).getByText('Alfa Fictícia')).toBeVisible();
  });

  it('alterna divisão e mostra as regiões intermediárias da API', async () => {
    abrir();
    await screen.findByRole('button', { name: /Metropolitana/ });
    fireEvent.click(screen.getByRole('button', { name: /Regiões intermediárias/ }));
    expect(await screen.findByRole('button', { name: /Vitória/ })).toBeVisible();
  });

  it('comercial não vê diferença nem acesso a não vinculados', async () => {
    abrir(
      {
        ...dados,
        escopo: 'carteira',
        faixas: { ...dados.faixas, diferenca_nao_discriminada: null },
      },
      COMERCIAL_ME,
    );
    await screen.findByText('Sem localização');
    expect(screen.queryByText(/Diferença não discriminada/)).toBeNull();
    expect(screen.queryByRole('link', { name: /vinculad/i })).toBeNull();
  });

  it('indica cobertura de crescimento e objetivo parcial', async () => {
    abrir();
    expect(await screen.findByText('(2 de 3 corretores)')).toBeVisible();
    expect(screen.getByText(/parcial/i)).toBeVisible();
  });

  it('mostra alertas e pesquisa fora deles sem repetir a consulta nem enviar nomes', async () => {
    const consultas = abrir();
    expect(await screen.findByText('Sem produção')).toBeVisible();
    expect(screen.getByText(/Em queda -4,0%/)).toBeVisible();
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'alfa ficticia' } });
    expect(screen.getByText('Alfa Fictícia')).toBeVisible();
    expect(screen.queryByText('Beta Fictícia')).toBeNull();
    expect(consultas).toHaveLength(1);
  });

  it('recupera de erro na consulta com nova tentativa', async () => {
    abrir(dados, GESTOR_ME, 1);
    fireEvent.click(await screen.findByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByRole('button', { name: /Metropolitana/ })).toBeVisible();
  });

  it('exporta a referência e os filtros atuais sem a busca local e avisa se o download falhar', async () => {
    const consultas = abrir();
    await screen.findByText('Sem localização');
    fireEvent.change(screen.getByLabelText('Produto'), { target: { value: 'auto' } });
    await screen.findByText('Sem localização');
    fireEvent.change(screen.getByLabelText('Responsável'), { target: { value: 'r1' } });
    await screen.findByText('Sem localização');
    fireEvent.click(screen.getByRole('button', { name: 'Acumulado do ano' }));
    await screen.findByText('Sem localização');
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'Alfa' } });
    fireEvent.click(screen.getByRole('button', { name: 'Baixar planilha' }));
    expect(await screen.findByText('Não foi possível baixar a planilha.')).toBeVisible();
    const arquivo = consultas.at(-1)!;
    expect(arquivo.pathname).toBe('/producao/regioes.xlsx');
    expect(Object.fromEntries(arquivo.searchParams)).toEqual({
      periodo: 'ano',
      referencia: '2026-11-25',
      divisao: 'micro',
      produto: 'auto',
      responsavel_id: 'r1',
    });
  });

  it('mostra estado vazio sem regiões', async () => {
    abrir({ ...dados, regioes: [], corretores: [], responsaveis: [] });
    expect(await screen.findByText('Sem produção nesta referência')).toBeVisible();
  });
});
