import { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';
import type { components } from '../api/schema';
import { ALERTAS_ATUALIZADOS } from '../components/alertas/alertas';
import { Link, useRouter } from '../router';
import { ehEtapasValidas, NOME_FONTE, quando } from './robos/robosUtils';
import { SEGURADORAS, type Cartao, type Fonte, type Rotina } from './robos/api';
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

/** undefined: lendo. null: a leitura falhou ou veio incompleta. */
function useLeituraSilenciosa<T>(ativo: boolean, rota: string, valida: (json: T) => boolean): T | null | undefined {
  const [dados, setDados] = useState<T | null>();
  useEffect(() => {
    if (!ativo) return;
    const controller = new AbortController();
    apiFetch(rota, { signal: controller.signal })
      .then((r) => r.json() as Promise<T>)
      .then((json) => {
        if (!controller.signal.aborted) setDados(valida(json) ? json : null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setDados(null);
      });
    return () => controller.abort();
    // valida é fixa por rota
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ativo, rota]);
  return dados;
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
  const item = (tom: ItemColeta['tom'], texto: string) => ({ id: r.id, nome: r.nome, tom, texto });
  if (r.situacao === 'manutencao') return item('espera', 'em manutenção');
  if (r.situacao === 'em_andamento') return item('espera', 'em andamento');
  if (!r.ultima_boa && (r.situacao === 'sem_registro' || r.situacao === 'sem_prazo')) {
    return item('fora', 'sem leitura');
  }
  const momento = r.ultima_boa ? quando(r.ultima_boa) : 'sem leitura';
  if (r.situacao === 'com_erro') return item('ruim', `erro · ${momento}`);
  if (r.situacao === 'atrasada') return item('espera', `atrasada · ${momento}`);
  return item(r.ultima_boa ? 'ok' : 'fora', momento);
}

function situacaoFonteItem(f: Fonte): ItemColeta {
  const nome = NOME_FONTE[f.id] ?? `${f.grupo === 'coleta' ? 'Coleta' : 'Leitura'} ${f.seguradora}`;
  const item = (tom: ItemColeta['tom'], texto: string) => ({ id: f.id, nome, tom, texto });
  // Estados que valem com ou sem data.
  if (f.situacao === 'restrito') return item('fora', 'sem acesso');
  if (f.situacao === 'desligado') return item('fora', 'desligada');
  if (f.situacao === 'rodando') {
    return item('espera', f.ultima_em ? `em andamento · tentativa ${quando(f.ultima_em)}` : 'em andamento');
  }
  if (f.situacao === 'sem_registro' || !f.ultima_em) return item('fora', 'sem leitura');
  const momento = quando(f.ultima_em);
  if (f.situacao === 'falha') return item('ruim', `erro · tentativa ${momento}`);
  if (f.situacao === 'ressalva') return item('espera', `ressalva · ${momento}`);
  return item('ok', momento);
}

function Indicador({ titulo, valor, nota }: {
  titulo: string;
  valor: number | null | undefined;
  nota?: string;
}) {
  const lido = typeof valor === 'number';
  return (
    <div className="inicio-indicador">
      <dt>{titulo}</dt>
      <dd>{lido ? valor : '—'}</dd>
      <small>{lido ? nota : valor === null ? 'Não consegui ler' : 'Lendo…'}</small>
    </div>
  );
}

/** Blocos operacionais compactos apenas para gestor e administrativo. */
export function PainelOperacional({ papel }: { papel: 'gestor' | 'administrativo' }) {
  const ehGestor = papel === 'gestor';
  const [agora] = useState(() => Date.now());
  const { desde, ate } = ultimos90Dias();

  const cadastros = useLeituraSilenciosa<Schemas['DashboardCadastro']>(
    true,
    `/cadastros/dashboard?de=${desde}&ate=${ate}`,
    (j) => Array.isArray(j?.parados?.itens) && typeof j.corretoras_sem_producao?.total === 'number',
  );
  const revisao = useLeituraSilenciosa<Schemas['FilaRevisao']>(
    ehGestor,
    '/base-corretores/revisao?por_pagina=1',
    (j) => typeof j?.total === 'number' && Boolean(j.abas),
  );
  const rotinas = useLeituraSilenciosa<Rotina[]>(true, '/robos/rotinas', (j) => Array.isArray(j) && j.length > 0);
  const visaoRobos = useLeituraSilenciosa<{ cartoes?: Cartao[] | null; fontes?: Fonte[] | null }>(
    true,
    '/robos/visao',
    (j) => Array.isArray(j?.cartoes) && Array.isArray(j?.fontes),
  );

  const listaRotinas = rotinas ?? [];
  const listaFontes = visaoRobos?.fontes ?? [];
  const listaCartoes = visaoRobos?.cartoes ?? [];

  const maisAntigoMs = cadastros?.parados.itens.reduce<number | null>((menor, item) => {
    const t = Date.parse(item.mais_antigo_em);
    return Number.isNaN(t) ? menor : menor == null || t < menor ? t : menor;
  }, null);
  const diasMaisAntigo =
    maisAntigoMs != null ? Math.max(0, Math.floor((agora - maisAntigoMs) / 86_400_000)) : null;

  // Mesmo critério de montarAvisos em robos/PrecisaDeVoce.tsx: Zurich e Youse não pedem aprovação.
  const previas = listaCartoes
    .filter((c) => SEGURADORAS.includes(c.robo) && c.robo !== 'zurich' && c.robo !== 'youse')
    .reduce((soma, c) => soma + (ehEtapasValidas(c.etapas) ? c.etapas.previa : 0), 0);

  // Com as fontes lidas, das rotinas entram só as coletas de produção que elas não cobrem.
  const rotinasNaLista = listaFontes.length > 0
    ? listaRotinas.filter((r) => r.id.startsWith('coleta_') && !listaFontes.some((f) => f.id === r.id))
    : listaRotinas;
  const pesoTom: Record<ItemColeta['tom'], number> = { ruim: 0, espera: 1, fora: 2, ok: 3 };
  const todosItensColeta = [
    ...rotinasNaLista.map(situacaoRotinaItem),
    ...listaFontes.map(situacaoFonteItem),
  ].sort((a, b) => pesoTom[a.tom] - pesoTom[b.tom]);
  const itensColeta = todosItensColeta.slice(0, 5);
  const omitidas = todosItensColeta.length - itensColeta.length;

  const resumoRotinas: string[] = [];
  const contarRotinas = (situacao: Rotina['situacao'], um: string, varios = um) => {
    const n = listaRotinas.filter((r) => r.situacao === situacao).length;
    if (n > 0) resumoRotinas.push(`${n} ${n === 1 ? um : varios}`);
  };
  contarRotinas('com_erro', 'com erro');
  contarRotinas('atrasada', 'atrasada', 'atrasadas');
  contarRotinas('manutencao', 'em manutenção');
  contarRotinas('sem_registro', 'sem leitura');
  contarRotinas('em_andamento', 'em andamento');
  if (ehGestor && previas > 0) {
    resumoRotinas.push(`${previas} ${previas === 1 ? 'prévia para aprovar' : 'prévias para aprovar'}`);
  }
  if (
    resumoRotinas.length === 0 &&
    todosItensColeta.some((i) => i.tom === 'ruim' || i.tom === 'espera' || i.texto === 'sem leitura')
  ) {
    resumoRotinas.push('Há leituras para conferir');
  }
  if (rotinas === null || visaoRobos === null) {
    resumoRotinas.push(resumoRotinas.length > 0 ? 'leitura incompleta' : 'Não consegui ler tudo');
  } else if (rotinas === undefined || visaoRobos === undefined) {
    resumoRotinas.push(resumoRotinas.length > 0 ? 'ainda lendo' : 'Lendo…');
  }

  const fontesCadastro = ehGestor ? [cadastros, revisao] : [cadastros];
  const totalPendenciasBase =
    (cadastros?.parados.total ?? 0) +
    (cadastros?.corretoras_sem_producao.total ?? 0) +
    (revisao?.total ?? 0);
  const falhouCadastro = fontesCadastro.includes(null);
  const lendoCadastro = fontesCadastro.includes(undefined);
  const resumoCadastro = totalPendenciasBase > 0
    ? `Pendências para destravar${falhouCadastro ? ' · leitura incompleta' : lendoCadastro ? ' · ainda lendo' : ''}`
    : falhouCadastro ? 'Não consegui ler tudo' : lendoCadastro ? 'Lendo…' : 'Tudo em dia';
  const diasParado = cadastros?.parados.dias_limite ?? 30;

  return (
    <div className="inicio-paineis">
      <section className="inicio-painel" aria-label="Cadastros e base">
        <div className="inicio-painel-topo">
          <h2>Cadastros e base</h2>
          <p className="inicio-painel-resumo">{resumoCadastro}</p>
        </div>
        <dl className="inicio-indicadores">
          <Indicador
            titulo={`Parados (${diasParado} dias ou mais)`}
            valor={cadastros && cadastros.parados.total}
            nota={
              cadastros && cadastros.parados.total > 0 && diasMaisAntigo != null
                ? `Envios a seguradoras; o mais antigo há ${diasMaisAntigo} dias`
                : 'Nenhum envio parado'
            }
          />
          <Indicador
            titulo="Sem produção (Bradesco)"
            valor={cadastros && cadastros.corretoras_sem_producao.total}
            nota={`Cadastradas sem venda em ${cadastros?.corretoras_sem_producao.dias_limite}d`}
          />
          {ehGestor ? (
            <Indicador
              titulo="Fila de revisão"
              valor={revisao && revisao.total}
              nota={revisao && revisao.total > 0 ? resumirAbas(revisao.abas) || 'Aguardando conferência' : 'Fila em dia'}
            />
          ) : null}
        </dl>
        <div className="inicio-painel-acoes">
          <Link to="/cadastros">Ver cadastros</Link>
          {ehGestor ? <Link to="/base-corretores/revisao">Abrir revisão</Link> : null}
        </div>
      </section>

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
        {omitidas > 0 ? (
          <p className="inicio-nota">
            Mais {omitidas} {omitidas === 1 ? 'fonte não aparece' : 'fontes não aparecem'} aqui.
          </p>
        ) : null}
        <div className="inicio-painel-acoes">
          <Link to="/robos">Abrir robôs</Link>
          {ehGestor && previas > 0 ? <Link to="/robos/pedidos?etapa=previa">Aprovar prévias</Link> : null}
        </div>
      </section>
    </div>
  );
}
