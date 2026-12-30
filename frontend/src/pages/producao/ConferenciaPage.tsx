import { MotionConfig, motion } from 'motion/react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../../api/client';
import { AppShell } from '../../components/AppShell';
import { IconChevronDown } from '../../components/Icons';
import { Acao, type Andamento } from '../../components/producao/conferencia/Acao';
import { BarraValor } from '../../components/producao/conferencia/BarraValor';
import '../../components/producao/conferencia/conferencia.css';
import { ConfirmarMetas } from '../../components/producao/conferencia/ConfirmarMetas';
import { Decisoes } from '../../components/producao/conferencia/Decisoes';
import { Detalhe, Linha } from '../../components/producao/conferencia/Detalhe';
import { Folha } from '../../components/comum/Folha';
import { Numero } from '../../components/comum/Numero';
import { Sanfona, type ItemSanfona } from '../../components/comum/Sanfona';
import {
  centavos,
  comPonto,
  mesesDaLista,
  nomeDoMes,
  notaDaLinha,
  reais,
  rotuloDoMes,
  textoConferido,
  textoErro,
  type Conferencia,
  type Seguradora,
} from '../../components/producao/conferencia/textos';
import { ProducaoErro, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';

const TEMPO_DO_FEITO = 1100; // o tempo de ler "Metas atualizadas" antes de a linha sair
const LARGA = '(min-width: 1180px)'; // a mesma largura do CSS

function useLarga(): boolean {
  const [larga, setLarga] = useState(() => window.matchMedia?.(LARGA).matches ?? false);
  useEffect(() => {
    const mq = window.matchMedia?.(LARGA);
    if (!mq) return;
    const mudou = () => setLarga(mq.matches);
    mq.addEventListener('change', mudou);
    return () => mq.removeEventListener('change', mudou);
  }, []);
  return larga;
}

/** Duas travas que não dependem de a tela redesenhar: resposta de antes de recomeçar e segundo clique. */
function useGuardas() {
  const vez = useRef(0);
  const ocupado = useRef(false);
  const recomecou = useCallback(() => { vez.current += 1; }, []);
  const seguir = useCallback(() => {
    const minha = vez.current;
    return () => vez.current === minha;
  }, []);
  const umPorVez = useCallback(async (tarefa: () => Promise<void>) => {
    if (ocupado.current) return;
    ocupado.current = true;
    try { await tarefa(); } finally { ocupado.current = false; }
  }, []);
  return { recomecou, seguir, umPorVez };
}

const ler = (mes: string, signal?: AbortSignal) =>
  apiFetch(`/producao/conferencia?mes=${mes}`, { signal }).then((r) => r.json() as Promise<Conferencia>);

const IconRefazer = (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" /><path d="M21 3v5h-5" />
  </svg>
);

function Placar({ dados, mes }: { dados: Conferencia | null; mes: string }) {
  if (!dados) {
    return <div className="conf-placar" role="status"><p className="conf-lendo">Conferindo {nomeDoMes(mes)}</p></div>;
  }
  if (dados.percentual === null) {
    return (
      <div>
        <div className="conf-placar"><p className="conf-sem-numero">Sem percentual</p></div>
        <p className="conf-suave">
          {dados.valor_total === null
            ? 'Nenhuma seguradora tem valor que entre na conta deste mês.'
            : `Os valores do mês somam ${reais(centavos(dados.valor_total)!)}, e essa soma não permite calcular um percentual.`}
        </p>
      </div>
    );
  }
  const texto = Number(dados.percentual).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return <div className="conf-placar"><Numero texto={`${texto}%`} /><p>do valor<br />está batendo</p></div>;
}

export function ConferenciaPage() {
  useDocumentTitle('Conferência de valores');
  const [meses] = useState(mesesDaLista);
  const [mes, setMes] = useState(meses[1]!); // o último mês encerrado, como no fechamento
  const [leitura, setLeitura] = useState(0);
  const [dados, setDados] = useState<Conferencia | null>(null);
  const [erro, setErro] = useState('');
  const [ver, setVer] = useState<string | null>(null);
  const [aberto, setAberto] = useState<string | null>(null);
  const [confirmar, setConfirmar] = useState<Seguradora | null>(null);
  const [andamentos, setAndamentos] = useState<Record<string, Andamento>>({});
  const [aviso, setAviso] = useState('');
  const larga = useLarga();
  const { recomecou, seguir, umPorVez } = useGuardas();
  const resultado = useRef<HTMLDivElement>(null);
  const lateral = useRef<HTMLElement>(null);

  useEffect(() => {
    const c = new AbortController();
    ler(mes, c.signal).then(setDados).catch((e: unknown) => { if (!c.signal.aborted) setErro(textoErro(e)); });
    return () => c.abort();
  }, [mes, leitura]);

  const recomecar = (novo = mes) => {
    setDados(null);
    setErro('');
    setVer(null);
    setAndamentos({});
    setAviso('');
    recomecou();
    setMes(novo);
    setLeitura((n) => n + 1);
  };

  const andar = (s: Seguradora, a: Andamento) => setAndamentos((antes) => ({ ...antes, [s.seguradora]: a }));
  const lerPortal = (s: Seguradora) => umPorVez(async () => {
    const vale = seguir();
    andar(s, { pedindo: true });
    let fim: Andamento;
    try {
      await apiFetch(`/producao/conferencia/${encodeURIComponent(s.seguradora)}/leitura`, { method: 'POST' });
      // A diferença continua na lista: só some quando a leitura terminar e o valor bater.
      fim = { feito: 'Leitura pedida. Confira de novo quando ela terminar.' };
    } catch (e) {
      fim = { erro: `A leitura não foi confirmada. ${comPonto(textoErro(e))}` };
    }
    if (vale()) andar(s, fim);
  });
  const fecharConfirmacao = async (reler: boolean) => {
    setConfirmar(null);
    if (!reler) return;
    const vale = seguir();
    setAviso('');
    try {
      const novos = await ler(mes);
      if (vale()) setDados(novos);
    } catch (e) {
      if (vale()) setAviso(`Os valores abaixo podem estar velhos: a tela não conseguiu ler de novo. ${textoErro(e)}`);
    }
  };
  const metasEnviadas = async (s: Seguradora) => {
    const vale = seguir();
    setConfirmar(null);
    setAviso('');
    andar(s, { feito: 'Metas atualizadas' });
    // O botão que abriu a confirmação some: o foco vai para a folha, se aberta, ou para o resultado.
    requestAnimationFrame(() => {
      const naFolha = document.querySelector<HTMLElement>('.peca-folha[open] .conf-fechar');
      (naFolha ?? resultado.current)?.focus({ preventScroll: true });
    });
    try {
      const [novos] = await Promise.all([ler(mes), new Promise((ok) => setTimeout(ok, TEMPO_DO_FEITO))]);
      if (!vale()) return;
      setDados(novos);
      andar(s, {});
    } catch (e) {
      if (vale()) setAviso(`As Metas foram atualizadas, mas a tela não leu os valores novos. ${textoErro(e)}`);
    }
  };
  const acao = (s: Seguradora, botaoLargo = false) => (
    <Acao s={s} andamento={andamentos[s.seguradora]} larga={botaoLargo}
      onAgir={() => (s.acao === 'ler_portal' ? void lerPortal(s) : setConfirmar(s))} />
  );

  const de = (...estados: Seguradora['estado'][]) => (dados?.seguradoras ?? []).filter((s) => estados.includes(s.estado));
  const [batem, naoBatem, faltam, fora] = [de('bate'), de('nao_bate'), de('falta_conferir'), de('fora')];
  const linhas = (lista: Seguradora[]) => lista.map((s) => {
    const valor = centavos(s.valor);
    return <Linha key={s.seguradora} nome={s.nome} valor={valor === null ? 'sem dado' : reais(valor)} nota={notaDaLinha(s)}>
      {s.acao || andamentos[s.seguradora]?.feito ? <span className="conf-acoes">{acao(s)}</span> : null}
    </Linha>;
  });
  const itens: ItemSanfona[] = [
    { id: 'batem', estado: 'ok' as const, titulo: `${batem.length} ${batem.length === 1 ? 'bate' : 'batem'}`, lista: batem },
    { id: 'faltam', estado: 'espera' as const, titulo: `${faltam.length} ${faltam.length === 1 ? 'falta' : 'faltam'} conferir`, lista: faltam },
    { id: 'fora', estado: 'fora' as const, titulo: `${fora.length} fora da conta`, lista: fora },
  ].filter((i) => i.lista.length > 0).map(({ lista, ...i }) => ({ ...i, conteudo: linhas(lista) }));

  // No computador o painel ao lado nunca fica vazio: sem escolha, mostra o primeiro problema da lista.
  const vista = dados?.seguradoras.find((s) => s.seguradora === ver) ?? (larga ? naoBatem[0] : undefined);
  const abrir = (s: Seguradora) => {
    setVer(s.seguradora);
    if (larga) lateral.current?.focus();
  };
  const detalhe = vista
    ? <Detalhe key={vista.seguradora} s={vista} mes={mes} onFechar={larga ? undefined : () => setVer(null)}
      acao={larga ? undefined : acao(vista, true)} />
    : null;
  const vazia = dados?.seguradoras.length === 0;
  const comLateral = larga && !!vista;

  return (
    <AppShell sectionTitle="Conferência">
      <MotionConfig reducedMotion="user">
        <div className="conf">
          <header className="conf-topo">
            <h1>Conferência de valores</h1>
            <span className="conf-mes">
              <label className="sr-only" htmlFor="conf-mes">Mês</label>
              <select id="conf-mes" value={mes} onChange={(e) => recomecar(e.target.value)}>
                {meses.map((m) => <option key={m} value={m}>{rotuloDoMes(m)}</option>)}
              </select>
              {IconChevronDown}
            </span>
          </header>
          {erro ? <ProducaoErro mensagem={erro} onRetry={() => recomecar()} /> : vazia ? (
            <ProducaoVazio titulo="Sem acesso aos valores"
              descricao="A conferência aparece para o gestor, para quem edita as Metas e para o titular da Justos. Seu usuário não tem acesso às Metas: peça a um gestor." />
          ) : (
            <div className="conf-grade" data-sozinha={!comLateral || undefined}>
              <div className="conf-coluna-principal">
                <section aria-label="Quanto do valor está batendo">
                  <Placar dados={dados} mes={mes} />
                  <BarraValor
                    seguradoras={dados?.seguradoras ?? null}
                    cabecalho={dados ? 'Composição do valor conferido' : undefined}
                  />
                </section>
                {dados ? (
                  <motion.div key={leitura} ref={resultado} tabIndex={-1} className="conf-resultado" initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }}
                    transition={{ type: 'spring', duration: 0.6, bounce: 0.15 }}>
                    {aviso ? <p className="alert alert-error" role="alert">{aviso}</p> : null}
                    <Decisoes itens={naoBatem} resta={faltam.length + fora.length > 0} onVer={abrir} acao={acao} />
                    <Sanfona itens={itens} aberto={aberto} onAbrir={setAberto} />
                    <div className="conf-rodape">
                      <span>{textoConferido(dados.conferido_em)}</span>
                      <button type="button" className="conf-refazer" onClick={() => recomecar()}>{IconRefazer}Conferir de novo</button>
                    </div>
                  </motion.div>
                ) : null}
              </div>
              {comLateral ? (
                <aside ref={lateral} className="conf-lateral" tabIndex={-1} aria-label="Detalhe da seguradora">
                  {detalhe}
                </aside>
              ) : null}
            </div>
          )}
          {!larga ? (
            <Folha aberta={!!vista} rotulo="Detalhe da seguradora" onFechar={() => setVer(null)}>{detalhe}</Folha>
          ) : null}
          {confirmar ? (
            <ConfirmarMetas s={confirmar} mes={mes} onFechar={(reler) => void fecharConfirmacao(reler)}
              onEnviado={() => void metasEnviadas(confirmar)} />
          ) : null}
        </div>
      </MotionConfig>
    </AppShell>
  );
}
