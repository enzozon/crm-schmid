import { render } from '@testing-library/react';
import { vi } from 'vitest';
import { App } from '../../App';
import {
  limparCatalogoEmMemoria,
  limparMotivosEmMemoria,
  ROBOS,
  SEGURADORAS,
  type Cartao,
  type ItemFila,
  type NomeRobo,
  type Rodada,
  type Semana,
} from './api';

// Só dados fictícios.
export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

export const iso = (minAtras: number) => new Date(Date.now() - minAtras * 60000).toISOString();

export function cartao(robo: NomeRobo, extra: Partial<Cartao> = {}): Cartao {
  return {
    robo,
    estado: 'no_ar',
    ultimo_batimento: iso(0),
    ultima_execucao: iso(5),
    proxima_execucao: iso(-10),
    taxa_7d: 75,
    taxa_30d: null,
    ultimo_erro: null,
    acionavel: robo !== 'backup',
    pedido_pendente: false,
    dias_sem_falha: 5,
    ultima_rodada: null,
    esperando: 0,
    bloqueio: null,
    ...extra,
  };
}

export function rodada(extra: Partial<Rodada> = {}): Rodada {
  return {
    id: 'r-1',
    robo: 'excelsior',
    iniciada_em: iso(12),
    terminada_em: iso(10),
    duracao_s: 75,
    resultado: 'ok',
    resumo: 'prévia: 1 par, previa_pronta',
    motivo: null,
    motivo_info: null,
    detalhe: {},
    prints: 0,
    ...extra,
  };
}

export function itemFila(extra: Partial<ItemFila> = {}): ItemFila {
  return {
    par_id: 'par-1',
    pedido_id: 'ped-1',
    protocolo: 'CAD-0001',
    corretora: 'Corretora Fictícia',
    desde: iso(90),
    situacao: 'esperando',
    motivo: null,
    preparo_situacao: null,
    preparo_motivo: null,
    ...extra,
  };
}

export const ERRO = {
  codigo: 'banco_nao_encontrado',
  em: iso(30),
  origem: 'execucao',
  id: 'eeeeeeee-0000-4000-8000-000000000001',
  robo: 'excelsior',
  tipo: 'dado',
  titulo: 'Banco fora da lista do site',
  par_id: null,
};

const GUIA = {
  robo: 'excelsior',
  tipo: 'dado',
  titulo: 'Banco fora da lista do site',
  o_que_aconteceu: 'O banco do pedido não existe na lista do site.',
  como_corrigir: 'Ajuste o banco do pedido.',
};

/** Estado da API simulada; cada teste muda o que precisa. */
export class ApiDeTeste {
  chamadas: string[] = [];
  cartoes: Cartao[] = ROBOS.map((r) => cartao(r));
  semana: Semana = {
    inicio: '2026-12-14',
    preparados: 0,
    esperando: 0,
    dias: ['14', '15', '16', '17', '18'].map((d) => ({ data: `2026-12-${d}`, preparados: 0 })),
  };
  filas: Partial<Record<NomeRobo, ItemFila[]>> = {};
  rodadas: Partial<Record<NomeRobo, Rodada[]>> = {};
  diagnostico: Record<string, unknown> | null = null;
  erros: unknown[] = [ERRO];
  /** Rotas (final da URL) que respondem com este status. */
  falhas: Record<string, number> = {};
  disparar: (robo: NomeRobo) => Response | Promise<Response> = () => json({ disparados: 1, ignorados: [] }, 202);
  print: (n: number) => Response = () => new Response(new Blob(['png-ficticio'], { type: 'image/png' }));

  total(final: string, metodo = 'GET') {
    return this.chamadas.filter((c) => c.startsWith(`${metodo} `) && c.endsWith(final)).length;
  }

  disparos() {
    return this.chamadas.flatMap((c) => /^POST .*\/robos\/([^/]+)\/disparar$/.exec(c)?.[1] ?? []);
  }

  montar(papel: 'gestor' | 'administrativo' | 'comercial', caminho = '/robos') {
    limparCatalogoEmMemoria();
    limparMotivosEmMemoria();
    window.history.replaceState(null, '', caminho);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = input instanceof Request ? input.url : input.toString();
      const metodo = init?.method ?? 'GET';
      this.chamadas.push(`${metodo} ${url}`);
      const falha = Object.entries(this.falhas).find(([final]) => url.endsWith(final));
      if (falha) return new Response(null, { status: falha[1] });
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Usuária Teste', email: 'teste@exemplo.com', papel });
      if (url.endsWith('/robos')) return json(this.cartoes);
      if (url.endsWith('/robos/semana')) return json(this.semana);
      if (url.endsWith('/robos/motivos')) return json({});
      if (url.endsWith('/robos/catalogo')) return json({ banco_nao_encontrado: GUIA });
      if (url.endsWith('/robos/seletores-propostos')) {
        return json([
          {
            execucao_id: 'e-9',
            em: iso(60),
            passo: 'empresa',
            seletor_sugerido: '#btnAvancar',
            confianca: 0.85,
            explicacao_pt: 'O botão Próximo mudou de id.',
          },
        ]);
      }
      if (url.includes('/robos/erros/execucao/')) {
        return json({
          ...ERRO,
          ...GUIA,
          tentativas: 2,
          seletores_falhos: null,
          passo: this.diagnostico ? 'empresa' : null,
          diagnostico: this.diagnostico,
        });
      }
      if (url.includes('/robos/erros')) return json({ itens: this.erros, proximo: null });
      const print = /\/prints\/(\d+)$/.exec(url);
      if (print) return this.print(Number(print[1]));
      const [, robo, recurso] = /\/robos\/([^/]+)\/(rodadas|fila|disparar)$/.exec(url) ?? [];
      const nome = robo as NomeRobo;
      if (recurso === 'rodadas') return json(this.rodadas[nome] ?? []);
      if (recurso === 'fila') return json(SEGURADORAS.includes(nome) ? (this.filas[nome] ?? []) : []);
      if (recurso === 'disparar' && metodo === 'POST') return this.disparar(nome);
      return new Response(null, { status: 404 });
    });
    render(<App />);
  }
}
