import { MotionConfig, motion } from 'motion/react';
import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '../../api/client';
import { AppShell } from '../../components/AppShell';
import { IconChevronDown } from '../../components/Icons';
import { BarraValor } from '../../components/producao/conferencia/BarraValor';
import '../../components/producao/conferencia/conferencia.css';
import { Decisoes } from '../../components/producao/conferencia/Decisoes';
import { Detalhe, Linha } from '../../components/producao/conferencia/Detalhe';
import { Folha } from '../../components/producao/conferencia/Folha';
import { Numero } from '../../components/producao/conferencia/Numero';
import { Sanfona, type ItemSanfona } from '../../components/producao/conferencia/Sanfona';
import {
  centavos,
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
  const larga = useLarga();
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
    setMes(novo);
    setLeitura((n) => n + 1);
  };

  const de = (...estados: Seguradora['estado'][]) => (dados?.seguradoras ?? []).filter((s) => estados.includes(s.estado));
  const [batem, naoBatem, faltam, fora] = [de('bate'), de('nao_bate'), de('falta_conferir'), de('fora')];
  const linhas = (lista: Seguradora[]) => lista.map((s) => {
    const valor = centavos(s.valor);
    return <Linha key={s.seguradora} nome={s.nome} valor={valor === null ? 'sem dado' : reais(valor)} nota={notaDaLinha(s)} />;
  });
  const itens: ItemSanfona[] = [
    { id: 'batem', estado: 'bate', titulo: `${batem.length} ${batem.length === 1 ? 'bate' : 'batem'}`, lista: batem },
    { id: 'faltam', estado: 'falta_conferir', titulo: `${faltam.length} ${faltam.length === 1 ? 'falta' : 'faltam'} conferir`, lista: faltam },
    { id: 'fora', estado: 'fora', titulo: `${fora.length} fora da conta`, lista: fora },
  ].filter((i) => i.lista.length > 0).map(({ lista, ...i }) => ({ ...i, conteudo: linhas(lista) }));

  const vista = dados?.seguradoras.find((s) => s.seguradora === ver);
  const abrir = (s: Seguradora) => {
    setVer(s.seguradora);
    if (larga) lateral.current?.focus();
  };
  const detalhe = vista
    ? <Detalhe key={vista.seguradora} s={vista} mes={mes} onFechar={larga ? undefined : () => setVer(null)} />
    : null;
  const vazia = dados?.seguradoras.length === 0;
  const comLateral = larga && naoBatem.length + (vista ? 1 : 0) > 0;

  return (
    <AppShell sectionTitle="Produção">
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
                  <BarraValor seguradoras={dados?.seguradoras ?? null} />
                </section>
                {dados ? (
                  <motion.div key={leitura} className="conf-resultado" initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }}
                    transition={{ type: 'spring', duration: 0.6, bounce: 0.15 }}>
                    <Decisoes itens={naoBatem} resta={faltam.length + fora.length > 0} onVer={abrir} />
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
                  {detalhe ?? <p className="conf-lateral-vazia">Toque em “Ver onde” para abrir uma seguradora.</p>}
                </aside>
              ) : null}
            </div>
          )}
          {!larga ? (
            <Folha aberta={!!vista} rotulo="Detalhe da seguradora" onFechar={() => setVer(null)}>{detalhe}</Folha>
          ) : null}
        </div>
      </MotionConfig>
    </AppShell>
  );
}
