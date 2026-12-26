import { render } from '@testing-library/react';
import { vi } from 'vitest';
import { App } from '../../App';
import {
  limparCatalogoEmMemoria,
  limparMotivosEmMemoria,
  ROBOS,
  SEGURADORAS,
  type Cartao,
  type Catalogo,
  type ErroRobo,
  type ItemFila,
  type LinkCompletar,
  type NomeRobo,
  type Rodada,
} from './api';

// Apenas dados fictícios (LGPD).
export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

export const iso = (minAtras: number) => new Date(Date.now() - minAtras * 60000).toISOString();

export function cartao(robo: NomeRobo, extra: Partial<Cartao> = {}): Cartao {
  const ehSeg = SEGURADORAS.includes(robo);
  return {
    robo,
    estado: 'no_ar',
    ultimo_batimento: iso(0),
    ultima_execucao: iso(5),
    proxima_execucao: ehSeg ? null : iso(-60),
    taxa_7d: 80,
    taxa_30d: null,
    ultimo_erro: null,
    acionavel: robo !== 'backup',
    pedido_pendente: false,
    ultima_rodada: null,
    bloqueio: null,
    etapas: ehSeg ? { falta_dado: 0, pronto: 0, previa: 0, esperando: 0 } : null,
    sete_dias: ehSeg ? { preparados: 0, enviados: 0, falhas: 0 } : null,
    envio_real: ehSeg ? false : null,
    pausado_motivo: null,
    versao: ehSeg ? { codigo: 'bb65b70', data: '2026-12-15', atual: true } : null,
    ultima_previa_em: null,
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
  const etapa = extra.etapa ?? 'pronto';
  const situacaoPadrao =
    etapa === 'pronto' ? 'esperando' : etapa === 'previa' ? 'previa_pronta' : null;
  return {
    par_id: 'par-1',
    pedido_id: 'ped-1',
    protocolo: 'CAD-0001',
    corretora: 'Corretora Exemplo Um',
    desde: iso(90),
    etapa,
    situacao: situacaoPadrao,
    motivo: null,
    faltas: etapa === 'falta_dado' ? ['conferencia'] : [],
    preparo_situacao: null,
    preparo_motivo: null,
    ...extra,
  };
}

export function erroRobo(extra: Partial<ErroRobo> = {}): ErroRobo {
  return {
    codigo: 'banco_nao_encontrado',
    em: iso(30),
    origem: 'execucao',
    id: 'eeeeeeee-0000-4000-8000-000000000001',
    robo: 'excelsior',
    tipo: 'dado',
    titulo: 'Banco fora da lista do site',
    par_id: 'par-1',
    resolvida: false,
    pedido_id: 'ped-1',
    protocolo: 'CAD-0001',
    corretora: 'Corretora Exemplo Um',
    ...extra,
  };
}

export const ERRO = erroRobo();

export const CATALOGO_PADRAO: Catalogo = {
  banco_nao_encontrado: {
    robo: 'excelsior',
    tipo: 'dado',
    titulo: 'Banco fora da lista do site',
    o_que_aconteceu: 'O banco do pedido não existe na lista do site.',
    como_corrigir: 'Ajuste o banco do pedido.',
  },
  segunda_etapa_nao_abriu: {
    robo: 'excelsior',
    tipo: 'tecnico',
    titulo: 'Segunda etapa não abriu',
    o_que_aconteceu: 'A segunda etapa do site não abriu após o CNPJ.',
    como_corrigir: 'Confira a SUSEP e dispare novamente.',
  },
  ja_cadastrado: {
    robo: 'bradesco_cadastro',
    tipo: 'dado',
    titulo: 'Já cadastrado na seguradora',
    o_que_aconteceu: 'A seguradora informou que o CNPJ já possui cadastro ativo.',
    como_corrigir: 'Confirme com a corretora e marque como já cadastrado.',
  },
};

export interface RequisicaoCapturada {
  metodo: string;
  url: string;
  corpo: unknown;
}

/** Estado da API simulada; cada teste muda o que precisa. */
export class ApiDeTeste {
  chamadas: string[] = [];
  requisicoes: RequisicaoCapturada[] = [];
  cartoes: unknown[] = ROBOS.map((r) => cartao(r));
  catalogo: Catalogo = { ...CATALOGO_PADRAO };
  fontes: unknown[] | null = [];
  rotinas: unknown[] = [];
  filas: Partial<Record<NomeRobo, unknown[]>> = {};
  rodadas: Partial<Record<NomeRobo, Rodada[]>> = {};
  diagnostico: Record<string, unknown> | null = null;
  erros: ErroRobo[] = [ERRO];
  /** 0: uma página só. Maior que 0 pagina `/robos/erros` com cursor numérico. */
  tamanhoPaginaErros = 0;
  /** Faz as páginas seguintes (com cursor) de `/robos/erros` falharem. */
  falharPaginaErros = false;
  /** Rotas (final ou trecho da URL) que respondem com este status. */
  falhas: Record<string, number> = {};

  disparar: (robo: NomeRobo, parIds: string[] | null) => Response | Promise<Response> = (
    _robo,
    parIds,
  ) => json({ disparados: parIds ? parIds.length : 1, ignorados: [] }, 202);

  pausar: (robo: NomeRobo, motivo: string | null) => Response | Promise<Response> = (
    robo,
    motivo,
  ) => {
    this.cartoes = this.cartoes.map((c) =>
      typeof c === 'object' && c !== null && (c as Cartao).robo === robo
        ? { ...(c as Cartao), pausado_motivo: motivo }
        : c,
    );
    return new Response(null, { status: 204 });
  };

  gerarLink: (pedidoId: string) => Response | Promise<Response> = (pedidoId) =>
    json(
      {
        link: `https://portal.exemplo.local/completar/${pedidoId}-token-ficticio`,
        expira_em: iso(-7 * 1440),
      } satisfies LinkCompletar,
      201,
    );

  print: (n: number) => Response = () =>
    new Response(new Blob(['png-ficticio'], { type: 'image/png' }));

  total(final: string, metodo = 'GET') {
    return this.chamadas.filter((c) => c.startsWith(`${metodo} `) && c.endsWith(final)).length;
  }

  disparos(): { robo: string; parIds: string[] | null }[] {
    return this.requisicoes.flatMap((r) => {
      const m = /\/robos\/([^/]+)\/disparar$/.exec(r.url);
      if (r.metodo !== 'POST' || !m?.[1]) return [];
      const corpo = r.corpo as { par_ids?: string[] } | undefined;
      return [{ robo: m[1], parIds: corpo?.par_ids ?? null }];
    });
  }

  montar(papel: 'gestor' | 'administrativo' | 'comercial', caminho = '/robos') {
    limparCatalogoEmMemoria();
    limparMotivosEmMemoria();
    window.history.replaceState(null, '', caminho);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = input instanceof Request ? input.url : input.toString();
      const metodo = (init?.method ?? 'GET').toUpperCase();
      let corpo: unknown = undefined;
      if (typeof init?.body === 'string' && init.body.length > 0) {
        try {
          corpo = JSON.parse(init.body) as unknown;
        } catch {
          corpo = init.body;
        }
      }
      this.chamadas.push(`${metodo} ${url}`);
      this.requisicoes.push({ metodo, url, corpo });

      const urlSemQuery = url.split('?')[0] ?? url;
      const falha = Object.entries(this.falhas).find(
        ([final]) => url.endsWith(final) || urlSemQuery.endsWith(final),
      );
      if (falha) return new Response(null, { status: falha[1] });

      if (url.endsWith('/auth/me')) {
        return json({
          id: 'u-1',
          nome: 'Usuária Teste',
          email: 'teste@exemplo.local',
          papel,
        });
      }
      if (url.endsWith('/robos')) return json(this.cartoes);
      if (url.endsWith('/robos/visao')) {
        if (this.falhas['/robos']) return new Response(null, { status: this.falhas['/robos'] });
        const rodadas = Object.fromEntries(
          ROBOS.map((r) => [r, this.falhas[`/robos/${r}/rodadas`] ? null : (this.rodadas[r] ?? [])]),
        );
        if (papel === 'comercial') {
          return json({ cartoes: null, filas: null, rodadas });
        }
        const filas = Object.fromEntries(
          ROBOS.map((r) => [
            r,
            this.falhas[`/robos/${r}/fila`]
              ? null
              : SEGURADORAS.includes(r)
                ? (this.filas[r] ?? [])
                : [],
          ]),
        );
        return json({ cartoes: this.cartoes, filas, rodadas, fontes: this.fontes });
      }
      if (url.endsWith('/robos/rotinas')) return json(this.rotinas);
      if (url.endsWith('/robos/motivos')) return json({});
      if (url.endsWith('/robos/catalogo')) return json(this.catalogo);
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

      const linkMatch = /\/cadastros\/pedidos\/([^/]+)\/link$/.exec(urlSemQuery);
      if (linkMatch?.[1] && metodo === 'POST') {
        return this.gerarLink(decodeURIComponent(linkMatch[1]));
      }

      if (url.includes('/robos/erros/execucao/')) {
        const guia = this.catalogo[ERRO.codigo]!;
        return json({
          ...ERRO,
          ...guia,
          tentativas: 2,
          seletores_falhos: null,
          passo: this.diagnostico ? 'empresa' : null,
          diagnostico: this.diagnostico,
        });
      }
      if (urlSemQuery.endsWith('/robos/erros')) {
        const query = new URL(url, 'http://localhost').searchParams;
        const roboFiltro = query.get('robo');
        const tipoFiltro = query.get('tipo');
        const todos = query.get('todos') === 'true';
        const filtrados = this.erros.filter((e) => {
          if (roboFiltro && e.robo !== roboFiltro) return false;
          if (tipoFiltro && e.tipo !== tipoFiltro) return false;
          if (!todos && !tipoFiltro && e.tipo === 'dado') return false;
          return true;
        });
        const cursor = query.get('cursor');
        if (cursor && this.falharPaginaErros) return json({ detail: 'erro' }, 500);
        const inicio = Number(cursor ?? 0);
        const fim = this.tamanhoPaginaErros ? inicio + this.tamanhoPaginaErros : filtrados.length;
        return json({
          itens: filtrados.slice(inicio, fim),
          proximo: fim < filtrados.length ? String(fim) : null,
        });
      }

      const print = /\/prints\/(\d+)$/.exec(urlSemQuery);
      if (print) return this.print(Number(print[1]));

      const [, robo, recurso] =
        /\/robos\/([^/]+)\/(rodadas|fila|disparar|pausa)$/.exec(urlSemQuery) ?? [];
      const nome = robo as NomeRobo;
      if (recurso === 'rodadas') return json(this.rodadas[nome] ?? []);
      if (recurso === 'fila') {
        return json(SEGURADORAS.includes(nome) ? (this.filas[nome] ?? []) : []);
      }
      if (recurso === 'pausa' && metodo === 'PUT') {
        if (papel !== 'gestor') return json({ detail: 'Acesso negado' }, 403);
        const motivo = (corpo as { motivo?: string | null } | undefined)?.motivo ?? null;
        if (motivo !== null && (motivo.trim().length < 3 || motivo.trim().length > 200)) {
          return json({ detail: 'Motivo inválido' }, 422);
        }
        return this.pausar(nome, motivo ? motivo.trim() : null);
      }
      if (recurso === 'disparar' && metodo === 'POST') {
        const ehSeg = SEGURADORAS.includes(nome);
        const parIds = (corpo as { par_ids?: string[] } | undefined)?.par_ids ?? null;
        if (ehSeg && (!Array.isArray(parIds) || parIds.length === 0)) {
          return json({ detail: 'par_ids obrigatório' }, 422);
        }
        const atual = this.cartoes.find(
          (c) => typeof c === 'object' && c !== null && (c as Cartao).robo === nome,
        ) as Cartao | undefined;
        if (atual?.pausado_motivo) {
          return json({ detail: 'robo_pausado' }, 409);
        }
        return this.disparar(nome, parIds);
      }
      return new Response(null, { status: 404 });
    });
    render(<App />);
  }
}
