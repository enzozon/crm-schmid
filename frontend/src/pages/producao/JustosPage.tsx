import { useCallback, useEffect, useMemo, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconCheck, IconWarning } from '../../components/Icons';
import { analisar, montarSerie, type Consulta } from '../../components/producao/justos/contas';
import { JustosAnalise } from '../../components/producao/justos/JustosAnalise';
import { JustosConfigurar } from '../../components/producao/justos/JustosConfigurar';
import { JustosVisaoGeral } from '../../components/producao/justos/JustosVisaoGeral';
import {
  listaMeses, listaPulados, nomeTitular, SEM_VOLTA, TIPO,
  type Coleta, type Manual, type Posicao, type Publicacao, type Titular,
} from '../../components/producao/justos/textos';
import { ProducaoErro, ProducaoSkeleton, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link } from '../../router';
import { formatarData } from '../../utils/documentos';
import { lerConfiguracao, reais, type Configuracao } from '../metas/api';

export type AbaJustos = 'visao' | 'analise' | 'configurar';

const LIMITE = 2 * 1024 * 1024;
const ACIMA_DO_LIMITE = 'O arquivo passa do limite de 2 MiB. Nada foi importado.';
const TITULO = { visao: 'Visão geral', analise: 'Análise', configurar: 'Configurar' } satisfies Record<AbaJustos, string>;

function erro(e: unknown): string {
  if (e instanceof ApiError && e.status === 413) return ACIMA_DO_LIMITE;
  return e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível concluir a operação Justos.';
}

async function consultar(owner: string, signal?: AbortSignal): Promise<Consulta> {
  const r = await apiFetch(`/justos/renda?usuario_id=${encodeURIComponent(owner)}`, { signal });
  return await r.json() as Consulta;
}

export function JustosPage({ aba }: { aba: AbaJustos }) {
  useDocumentTitle(`Produção · Justos · ${TITULO[aba]}`);
  const { user } = useAuth();
  const [cfg, setCfg] = useState<Configuracao | null>(null);
  const [titulares, setTitulares] = useState<Titular[]>([]);
  const [manuais, setManuais] = useState<Manual[]>([]);
  const [erroManuais, setErroManuais] = useState('');
  const [coleta, setColeta] = useState<Coleta | null>(null);
  const [erroColeta, setErroColeta] = useState('');
  const [owner, setOwner] = useState('');
  const [consulta, setConsulta] = useState<Consulta | null>(null);
  /** Resultado da última ação, mostrado só na aba em que ela foi feita. */
  const [aviso, setAviso] = useState<{ texto: string; ok: boolean; aba: AbaJustos } | null>(null);
  const [falha, setFalha] = useState('');
  const [tentativa, setTentativa] = useState(0);
  const [erroLeitura, setErroLeitura] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const lerManuais = useCallback(async (signal?: AbortSignal) => {
    try {
      const r = await apiFetch('/justos/renda/manuais', { signal });
      setManuais(await r.json() as Manual[]);
      setErroManuais('');
    } catch {
      if (!signal?.aborted) setErroManuais('Não foi possível ler os lançamentos manuais. A lista pode estar incompleta ou desatualizada; recarregue a página.');
    }
  }, []);
  const lerColeta = useCallback(async (signal?: AbortSignal) => {
    try {
      const r = await apiFetch('/justos/coleta', { signal });
      const lida = await r.json() as Coleta;
      setColeta(lida);
      setOwner((atual) => atual || lida.titular_id || '');
      setErroColeta('');
    } catch {
      if (!signal?.aborted) setErroColeta('Não foi possível ler a coleta automática. Recarregue a página.');
    }
  }, []);
  useEffect(() => {
    const c = new AbortController();
    lerConfiguracao(c.signal).then(async (r) => {
      setCfg(r);
      if (!r.editor) {
        if (user) setOwner(user.id);
        return;
      }
      void lerManuais(c.signal);
      void lerColeta(c.signal);
      const lista = await apiFetch('/justos/renda/titulares', { signal: c.signal });
      setTitulares(await lista.json() as Titular[]);
    }).catch((e: unknown) => { if (!c.signal.aborted) setFalha(erro(e)); });
    return () => c.abort();
  }, [user, lerManuais, lerColeta, tentativa]);
  useEffect(() => {
    if (!owner) return;
    const c = new AbortController();
    consultar(owner, c.signal)
      .then(setConsulta)
      .catch((e: unknown) => { if (!c.signal.aborted) { setConsulta(null); setFalha(erro(e)); } });
    return () => c.abort();
  }, [owner, tentativa]);
  /** Roda a ação do editor, mostra a mensagem dela e relê a tela. O 404 e o 409 também releem:
   * algo mudou no servidor. */
  const executar = async (acao: () => Promise<string>) => {
    setOcupado(true);
    setErroLeitura('');
    setAviso(null);
    let reler = true;
    try {
      setAviso({ texto: await acao(), ok: true, aba });
    } catch (e) {
      setAviso({ texto: erro(e), ok: false, aba });
      reler = e instanceof ApiError && (e.status === 404 || e.status === 409);
    }
    try {
      if (reler) {
        await Promise.all([lerManuais(), lerColeta()]);
        if (owner) setConsulta(await consultar(owner));
      }
    } catch {
      setErroLeitura('Não foi possível reler a posição. Os dados abaixo podem estar desatualizados; recarregue a página.');
    } finally { setOcupado(false); }
  };
  const importar = async (file: File) => {
    const recusar = (texto: string) => setAviso({ texto, ok: false, aba });
    if (file.size > LIMITE) { recusar(ACIMA_DO_LIMITE); return; }
    let pacote: unknown;
    try { pacote = JSON.parse(await file.text()); }
    catch { recusar('O arquivo não é um JSON válido. Exporte de novo pelo bot.'); return; }
    await executar(async () => {
      const r = await apiFetch('/justos/renda', { method: 'POST', body: { usuario_id: owner, pacote } });
      return (await r.json() as Posicao).ativa ? 'Posição importada. Reimportar o mesmo arquivo não duplica valores.'
        : 'Este arquivo já foi importado e substituído. A posição atual foi preservada.';
    });
  };
  const salvarColeta = (titular: string, ligada: boolean) => void executar(async () => {
    await apiFetch('/justos/coleta', { method: 'PUT', body: { titular_id: titular, ligada } });
    return ligada ? 'Coleta automática ligada. A próxima leitura dos portais já inclui a Justos.' : 'Coleta automática desligada.';
  });
  const publicar = (id: string) => void executar(async () => {
    const p = await (await apiFetch(`/justos/renda/${id}/publicar`, { method: 'POST' })).json() as Publicacao;
    const puladas = listaPulados(p.competencias_puladas);
    return `Publicada nas Metas: ${listaMeses(p.competencias_publicadas)}.`
      + (puladas && ` Ficaram de fora: ${puladas}.`)
      + (p.competencias_fora.length > 0 ? ` Meses fechados que esta posição não altera: ${listaMeses(p.competencias_fora)}.` : '');
  });
  const despublicar = (id: string, meses: string) => {
    const suspende = coleta?.publicar_automatico && coleta.titular_id === owner
      ? ' A atualização automática fica suspensa até você publicar de novo.' : '';
    if (!window.confirm(`Despublicar a Justos de ${meses}? O realizado sai das Metas. ${SEM_VOLTA}${suspende}`)) return;
    void executar(async () => {
      await apiFetch(`/justos/renda/${id}/despublicar`, { method: 'POST' });
      return `Posição despublicada: ${meses}. Meses fechados não mudaram.`;
    });
  };
  const excluirManual = (m: Manual) => {
    const alvo = `${TIPO[m.tipo].toLowerCase()} manual Justos de ${m.titular} de ${formatarData(m.data)}, no valor de ${reais(m.valor_centavos)}`;
    const efeito = m.tipo === 'venda' ? 'O valor sai das Metas'
      : 'O total do mês volta ao corte anterior, se houver,';
    if (!window.confirm(`Excluir ${alvo}? ${efeito} e não dá para desfazer.`)) return;
    void executar(async () => {
      await apiFetch(`/justos/renda/manuais/${m.tipo}/${m.id}?data=${m.data}&valor_centavos=${m.valor_centavos}`, { method: 'DELETE' });
      return `Lançamento excluído: ${alvo}.`;
    });
  };
  const vigente = consulta?.vigente;
  const abertas = consulta?.oficial.filter((o) => o.aberta) ?? [];
  const publicadas = [...new Set(abertas.map((o) => o.importacao_id))].map((id) => ({
    id, meses: listaMeses(abertas.filter((o) => o.importacao_id === id).map((o) => o.mes.month)),
  }));
  const ativaAutomatica = vigente?.origem === 'portal' && !!coleta?.ligada && !coleta.publicar_automatico
    && coleta.titular_id === vigente.usuario_id
    && (vigente.competencias_pendentes.length > 0 || abertas.some((o) => o.importacao_id === vigente.id));
  const inativo = titulares.some((t) => t.id === owner && !t.ativo);
  const editor = cfg?.editor ?? false;
  const serie = useMemo(() => (consulta ? montarSerie(consulta) : null), [consulta]);
  const analise = useMemo(() => (serie ? analisar(serie) : null), [serie]);
  const tentarDeNovo = () => { setFalha(''); setTentativa((n) => n + 1); };
  const trocarTitular = (id: string) => {
    if (id === owner) return;
    setConsulta(null);
    setErroLeitura('');
    setFalha('');
    setAviso(null);
    setOwner(id);
  };
  // Só depois de saber quem é o titular da coleta dá para dizer que falta escolher um.
  const carregando = !falha && (!cfg || (owner ? !consulta : cfg.editor && !coleta && !erroColeta));

  const publicarNasMetas = editor && vigente && (vigente.competencias_pendentes.length > 0 || ativaAutomatica) ? {
    meses: vigente.competencias_pendentes,
    reativa: ativaAutomatica,
    bloqueio: inativo ? 'Titular inativo nas Metas: dá para consultar e despublicar, não para publicar.'
      : vigente.pacote.state !== 'homologado' ? 'A posição ainda tem pendências e não pode ser publicada.' : null,
    ocupado,
    acao: () => publicar(vigente.id),
  } : undefined;

  let conteudo;
  if (aba === 'configurar') {
    conteudo = !cfg ? null : !editor ? <section className="surface-card empty-state" aria-label="Acesso restrito">
      <h2 className="empty-title">Acesso restrito</h2>
      <p className="empty-desc">Só quem edita as Metas configura a Justos.</p>
      <Link to="/producao/justos" className="btn btn-secondary">Voltar para a Visão geral</Link>
    </section> : <>
      {erroManuais && <div className="alert alert-error just-aviso" role="alert">{IconAlert}<span>{erroManuais}</span></div>}
      <JustosConfigurar coleta={coleta} titulares={titulares} manuais={manuais} publicadas={publicadas} ocupado={ocupado}
        podeImportar={!!owner && !inativo} salvarColeta={salvarColeta} importar={(f) => void importar(f)}
        despublicar={despublicar} excluirManual={excluirManual} />
    </>;
  } else if (carregando || falha) {
    conteudo = null;
  } else if (!owner) {
    conteudo = <ProducaoVazio titulo="Escolha o titular" descricao="Selecione no topo de quem é a produção da Justos. Com a coleta configurada, a tela abre direto no titular dela." />;
  } else if (!consulta || !serie || !analise) {
    conteudo = <ProducaoVazio titulo="Nenhuma produção da Justos" descricao={editor
      ? 'Ainda não há leitura para este titular. Ligue a coleta ou importe um arquivo em Configurar.'
      : 'Os números aparecem aqui depois da primeira leitura do portal.'} />;
  } else if (aba === 'analise') {
    conteudo = <JustosAnalise analise={analise} comissaoVisivel={consulta.comissao_visivel} />;
  } else {
    conteudo = <JustosVisaoGeral consulta={consulta} serie={serie} analise={analise}
      coleta={coleta?.titular_id === owner && vigente?.origem !== 'arquivo' ? coleta : null} publicar={publicarNasMetas} />;
  }

  return <AppShell sectionTitle="Justos" sectionParent={{ to: '/producao', label: 'Produção' }}>
    <ProducaoSubnav editorJustos={editor} acaoJustos={editor && <label className="just-titular">
      <span>Titular das Metas</span>
      <select className="select select-compact" value={owner} onChange={(e) => trocarTitular(e.target.value)} disabled={ocupado}>
        <option value="">Selecione o titular</option>
        {titulares.map((t) => <option value={t.id} key={t.id}>{nomeTitular(t)}</option>)}
      </select>
    </label>} />
    {falha && <ProducaoErro mensagem={falha} onRetry={tentarDeNovo} />}
    {erroColeta && <div className="alert alert-error just-aviso" role="alert">{IconAlert}<span>{erroColeta}</span></div>}
    {aviso?.aba === aba && <div className={`alert just-aviso ${aviso.ok ? 'alert-success' : 'alert-warn'}`} role="status">
      {aviso.ok ? IconCheck : IconWarning}<span>{aviso.texto}</span>
    </div>}
    {erroLeitura && <div className="alert alert-error just-aviso" role="alert">{IconAlert}<span>{erroLeitura}</span></div>}
    {inativo && aba === 'configurar' && <p className="chart-note just-aviso">Titular inativo nas Metas: dá para consultar e despublicar, não para importar nem publicar.</p>}
    {carregando && (aba !== 'configurar' || !cfg) && <ProducaoSkeleton label="Carregando a Justos…" />}
    {conteudo}
  </AppShell>;
}
