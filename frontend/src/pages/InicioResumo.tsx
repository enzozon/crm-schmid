import { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';
import type { components } from '../api/schema';
import { ALERTAS_ATUALIZADOS } from '../components/alertas/alertas';
import { Link, useRouter } from '../router';
import { NOME_FONTE, quando } from './robos/robosUtils';
import type { Cartao, Fonte, Rotina } from './robos/api';
import './InicioResumo.css';

type Schemas = components['schemas'];

interface ResumoAlertasDetalhado {
  abertos: number;
  urgentes: number;
  porTipo: Record<string, number>;
}

const DATA_BR = new Intl.DateTimeFormat('sv-SE', { timeZone: 'America/Sao_Paulo' });

function ultimos90Dias(): { desde: string; ate: string } {
  const ate = DATA_BR.format(new Date());
  const inicio = new Date(`${ate}T00:00:00Z`);
  inicio.setUTCDate(inicio.getUTCDate() - 89);
  return { desde: inicio.toISOString().slice(0, 10), ate };
}

/** Lê /alertas/resumo mantendo o total de abertos, urgentes e a quebra por tipo. */
export function useResumoAlertasDetalhado(ativo: boolean): ResumoAlertasDetalhado | null {
  const [resumo, setResumo] = useState<Schemas['ResumoAlertas'] | null>(null);
  const [tick, setTick] = useState(0);
  const { location } = useRouter();

  useEffect(() => {
    const aoAtualizar = () => setTick((t) => t + 1);
    window.addEventListener(ALERTAS_ATUALIZADOS, aoAtualizar);
    return () => window.removeEventListener(ALERTAS_ATUALIZADOS, aoAtualizar);
  }, []);

  useEffect(() => {
    if (!ativo) return;
    const controller = new AbortController();
    apiFetch('/alertas/resumo', { signal: controller.signal })
      .then((r) => r.json() as Promise<Schemas['ResumoAlertas']>)
      .then((r) => {
        if (r && typeof r.por_tipo === 'object' && r.por_tipo !== null) {
          setResumo(r);
        }
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [ativo, tick, location.pathname]);

  if (!resumo) return null;
  const abertos = Object.values(resumo.por_tipo).reduce((soma, n) => soma + n, 0);
  return {
    abertos,
    urgentes: resumo.urgencia_alta ?? 0,
    porTipo: resumo.por_tipo,
  };
}

export function descreverTiposAlerta(porTipo: Record<string, number>): string | null {
  const paradas = porTipo.parada ?? 0;
  const quedas = (porTipo.queda_mes_ano_anterior ?? 0) + (porTipo.queda_acumulado_ano ?? 0);
  const partes: string[] = [];
  if (paradas > 0) {
    partes.push(`${paradas} ${paradas === 1 ? 'corretora parada' : 'corretoras paradas'}`);
  }
  if (quedas > 0) {
    partes.push(`${quedas} ${quedas === 1 ? 'queda na produção' : 'quedas na produção'}`);
  }
  return partes.length > 0 ? `${partes.join(' · ')}.` : null;
}

function useLeituraSilenciosa<T>(ativo: boolean, rota: string): T | null {
  const [dados, setDados] = useState<T | null>(null);
  useEffect(() => {
    if (!ativo) return;
    const controller = new AbortController();
    apiFetch(rota, { signal: controller.signal })
      .then((r) => r.json() as Promise<T>)
      .then((json) => {
        if (!controller.signal.aborted) setDados(json);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [ativo, rota]);
  return ativo ? dados : null;
}

const ROTULO_ABA: Record<string, string> = {
  match_nome: 'por nome',
  divergencia_receita: 'Receita',
  novo_no_portal: 'novas no portal',
  saiu_do_portal: 'saíram do portal',
  divergencia_status: 'status',
  divergencia_susep: 'SUSEP',
};

function resumirAbas(abas: Record<string, number>): string {
  const itens = Object.entries(abas)
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3)
    .map(([chave, n]) => `${n} ${ROTULO_ABA[chave] ?? chave.replace(/_/g, ' ')}`);
  return itens.join(', ');
}

interface ItemColeta {
  id: string;
  nome: string;
  tom: 'ok' | 'espera' | 'ruim' | 'fora';
  texto: string;
}

function situacaoRotinaItem(r: Rotina): ItemColeta {
  if (!r.ultima_boa && (r.situacao === 'sem_registro' || r.situacao === 'sem_prazo')) {
    return { id: r.id, nome: r.nome, tom: 'fora', texto: 'sem leitura' };
  }
  const momento = r.ultima_boa ? quando(r.ultima_boa) : 'sem leitura';
  if (r.situacao === 'com_erro') {
    return { id: r.id, nome: r.nome, tom: 'ruim', texto: `erro · ${momento}` };
  }
  if (r.situacao === 'atrasada') {
    return { id: r.id, nome: r.nome, tom: 'espera', texto: `atrasada · ${momento}` };
  }
  if (r.situacao === 'manutencao') {
    return { id: r.id, nome: r.nome, tom: 'espera', texto: 'em manutenção' };
  }
  return { id: r.id, nome: r.nome, tom: r.ultima_boa ? 'ok' : 'fora', texto: momento };
}

function situacaoFonteItem(f: Fonte): ItemColeta {
  const nome = NOME_FONTE[f.id] ?? `${f.grupo === 'coleta' ? 'Coleta' : 'Leitura'} ${f.seguradora}`;
  if (f.situacao === 'sem_registro' || !f.ultima_em) {
    return { id: f.id, nome, tom: 'fora', texto: 'sem leitura' };
  }
  const momento = quando(f.ultima_em);
  if (f.situacao === 'falha') {
    return { id: f.id, nome, tom: 'ruim', texto: `erro · ${momento}` };
  }
  if (f.situacao === 'ressalva') {
    return { id: f.id, nome, tom: 'espera', texto: `ressalva · ${momento}` };
  }
  if (f.situacao === 'desligado') {
    return { id: f.id, nome, tom: 'fora', texto: 'desligada' };
  }
  return { id: f.id, nome, tom: 'ok', texto: momento };
}

/** Blocos operacionais compactos apenas para gestor e administrativo. */
export function PainelOperacional({ papel }: { papel: 'gestor' | 'administrativo' }) {
  const ehGestor = papel === 'gestor';
  const [agora] = useState(() => Date.now());
  const { desde, ate } = ultimos90Dias();

  const cadastros = useLeituraSilenciosa<Schemas['DashboardCadastro']>(
    true,
    `/cadastros/dashboard?de=${desde}&ate=${ate}`,
  );
  const revisao = useLeituraSilenciosa<Schemas['FilaRevisao']>(
    ehGestor,
    '/base-corretores/revisao?por_pagina=1',
  );
  const rotinas = useLeituraSilenciosa<Rotina[]>(true, '/robos/rotinas');
  const visaoRobos = useLeituraSilenciosa<{ cartoes?: Cartao[] | null; fontes?: Fonte[] | null }>(
    true,
    '/robos/visao',
  );

  const temCadastros = Boolean(cadastros || revisao);
  const listaRotinas = Array.isArray(rotinas) ? rotinas : [];
  const listaFontes = Array.isArray(visaoRobos?.fontes) ? visaoRobos.fontes : [];
  const listaCartoes = Array.isArray(visaoRobos?.cartoes) ? visaoRobos.cartoes : [];
  const temRobos = listaRotinas.length > 0 || listaFontes.length > 0 || listaCartoes.length > 0;

  if (!temCadastros && !temRobos) {
    return null;
  }

  const maisAntigoMs = cadastros?.parados.itens.reduce<number | null>((menor, item) => {
    const t = Date.parse(item.mais_antigo_em);
    return Number.isNaN(t) ? menor : menor == null || t < menor ? t : menor;
  }, null);
  const diasMaisAntigo =
    maisAntigoMs != null ? Math.max(0, Math.floor((agora - maisAntigoMs) / 86_400_000)) : null;

  const comErro = listaRotinas.filter((r) => r.situacao === 'com_erro').length;
  const atrasadas = listaRotinas.filter((r) => r.situacao === 'atrasada').length;
  const previas = listaCartoes.reduce((soma, c) => soma + (c.etapas?.previa ?? 0), 0);

  const resumoRotinas: string[] = [];
  if (comErro > 0) resumoRotinas.push(`${comErro} com erro`);
  if (atrasadas > 0) resumoRotinas.push(`${atrasadas} ${atrasadas === 1 ? 'atrasada' : 'atrasadas'}`);
  if (ehGestor && previas > 0) {
    resumoRotinas.push(`${previas} ${previas === 1 ? 'prévia para aprovar' : 'prévias para aprovar'}`);
  }

  const pesoTom: Record<ItemColeta['tom'], number> = { ruim: 0, espera: 1, fora: 2, ok: 3 };
  const todosItensColeta: ItemColeta[] = [];
  const bradescoRotina = listaRotinas.find((r) => r.id === 'coleta_bradesco');
  if (bradescoRotina) todosItensColeta.push(situacaoRotinaItem(bradescoRotina));
  for (const fonte of listaFontes) {
    todosItensColeta.push(situacaoFonteItem(fonte));
  }
  if (todosItensColeta.length === 0) {
    for (const r of listaRotinas) {
      todosItensColeta.push(situacaoRotinaItem(r));
    }
  }
  const itensColeta = [...todosItensColeta]
    .sort((a, b) => pesoTom[a.tom] - pesoTom[b.tom])
    .slice(0, 5);

  const totalPendenciasBase =
    (cadastros?.parados.total ?? 0) +
    (cadastros?.corretoras_sem_producao.total ?? 0) +
    (revisao?.total ?? 0);

  return (
    <div className="inicio-paineis">
      {temCadastros ? (
        <section className="inicio-painel" aria-label="Cadastros e base">
          <div className="inicio-painel-topo">
            <h2>Cadastros e base</h2>
            <p className="inicio-painel-resumo">
              {totalPendenciasBase > 0 ? 'Pendências para destravar' : 'Tudo em dia'}
            </p>
          </div>
          <dl className="inicio-indicadores">
            {cadastros ? (
              <>
                <div className="inicio-indicador">
                  <dt>Parados (&gt; {cadastros.parados.dias_limite} dias)</dt>
                  <dd>{cadastros.parados.total}</dd>
                  <small>
                    {cadastros.parados.total > 0 && diasMaisAntigo != null
                      ? `Mais antigo há ${diasMaisAntigo} dias`
                      : 'Nenhum pedido travado'}
                  </small>
                </div>
                <div className="inicio-indicador">
                  <dt>Sem produção (Bradesco)</dt>
                  <dd>{cadastros.corretoras_sem_producao.total}</dd>
                  <small>Cadastradas sem venda em {cadastros.corretoras_sem_producao.dias_limite}d</small>
                </div>
              </>
            ) : null}
            {revisao ? (
              <div className="inicio-indicador">
                <dt>Fila de revisão</dt>
                <dd>{revisao.total}</dd>
                <small>{revisao.total > 0 ? resumirAbas(revisao.abas) || 'Aguardando conferência' : 'Fila em dia'}</small>
              </div>
            ) : null}
          </dl>
          <div className="inicio-painel-acoes">
            {cadastros ? <Link to="/cadastros">Ver cadastros</Link> : null}
            {revisao ? <Link to="/base-corretores/revisao">Abrir revisão</Link> : null}
          </div>
        </section>
      ) : null}

      {temRobos ? (
        <section className="inicio-painel" aria-label="Coletas e robôs">
          <div className="inicio-painel-topo">
            <h2>Coletas e robôs</h2>
            <p className="inicio-painel-resumo">
              {resumoRotinas.length > 0 ? resumoRotinas.join(' · ') : 'Rotinas em dia'}
            </p>
          </div>
          {itensColeta.length > 0 ? (
            <ul className="inicio-painel-lista">
              {itensColeta.map((item) => (
                <li key={item.id} data-tom={item.tom}>
                  <i aria-hidden="true" />
                  <strong>{item.nome}</strong>
                  <span>{item.texto}</span>
                </li>
              ))}
            </ul>
          ) : null}
          <div className="inicio-painel-acoes">
            <Link to="/robos">Abrir robôs</Link>
            {ehGestor && previas > 0 ? <Link to="/robos/pedidos">Aprovar prévias</Link> : null}
          </div>
        </section>
      ) : null}
    </div>
  );
}
