import { type ReactNode, useEffect, useRef, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconCheck, IconSearch, IconUpload, IconWarning } from '../../components/Icons';
import { Numero } from '../../components/comum/Numero';
import { ProducaoAcessoRestrito, ProducaoErro, ProducaoSkeleton, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarInteiro, podeVerMapfre } from '../../utils/producaoFormat';
import { reais } from '../metas/api';
import './MapfrePage.css';

type Producao = components['schemas']['ProducaoMapfre'];
type Mes = components['schemas']['MesMapfre'];
type Previa = components['schemas']['PreviaMapfre'];
type Publicacao = components['schemas']['PublicacaoMapfre'];

// shortcut: a API não informa os anos com relatório; a lista começa em 2025.
const PRIMEIRO_ANO = 2025;
const NOMES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
/** Acima disso o ranking mostra a busca e recolhe a cauda. */
const LISTA_CURTA = 10;

// Meses são sempre 'AAAA-MM-01'; nada de Date, para o fuso não trocar o mês.
const nomeMes = (mes: string) => NOMES[Number(mes.slice(5, 7)) - 1] ?? mes;
const porExtenso = (mes: string) => `${nomeMes(mes)} de ${mes.slice(0, 4)}`;
const maiuscula = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
const curto = (c: number) => `${formatarInteiro(Math.round(c / 100000))} mil`;
const plural = (n: number, um: string, varios: string) => `${formatarInteiro(n)} ${n === 1 ? um : varios}`;
const lista = (itens: string[]) =>
  itens.length > 1 ? `${itens.slice(0, -1).join(', ')} e ${itens.at(-1)}` : itens.join('');
const percentual = (p: number) => `${p.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
const comSinal = (c: number) => `${c > 0 ? '+' : ''}${reais(c)}`;

function mesAnterior(mes: string): string {
  const [a = 0, m = 0] = mes.split('-').map(Number);
  return m === 1 ? `${a - 1}-12-01` : `${a}-${String(m - 1).padStart(2, '0')}-01`;
}

/** Os últimos 24 meses até o atual, do mais novo para o mais antigo. */
function mesesParaEnvio(): string[] {
  const hoje = new Date();
  return Array.from({ length: 24 }, (_, i) => {
    const total = hoje.getFullYear() * 12 + hoje.getMonth() - i;
    return `${Math.floor(total / 12)}-${String((total % 12) + 1).padStart(2, '0')}-01`;
  });
}

/** Com movimento reduzido, o número aparece direto, sem rolar. */
function semMovimento(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function Grande({ texto }: { texto: string }) {
  return <span className="mapfre-grande">{semMovimento() ? texto : <Numero texto={texto} />}</span>;
}

function Topo({ children, voltar }: { children?: ReactNode; voltar: ReactNode }) {
  return (
    <div className="p1-seg-header">
      <div className="p1-seg-title-wrap">
        <span className="seg-logo-plate seg-logo-plate-sm"><img src="/seguradoras/mapfre.svg" alt="MAPFRE" /></span>
        <div>
          <h1 className="p1-seg-brand-title">Produção · MAPFRE</h1>
          <p className="p1-seg-brand-desc">Prêmio emitido líquido, pelo relatório mensal que a MAPFRE manda por e-mail.</p>
        </div>
      </div>
      <div className="p1-seg-actions">{voltar}{children}</div>
    </div>
  );
}

function Indicador({ rotulo, children, sub }: { rotulo: string; children: ReactNode; sub?: ReactNode }) {
  return (
    <article className="mapfre-indicador">
      <p className="mapfre-indicador-rotulo">{rotulo}</p>
      <p className="mapfre-indicador-valor">{children}</p>
      {sub ? <p className="mapfre-indicador-sub">{sub}</p> : null}
    </article>
  );
}

interface Linha {
  chave: string;
  nome: string;
  codigo?: string;
  lancamentos: number;
  valor: number;
  /** Lugar no ranking do mês inteiro, que a busca não muda. */
  posicao?: number;
  /** Código que ainda não está ligado a uma corretora do CRM (só na prévia). */
  solto?: boolean;
}

/** `total` liga a coluna de participação; `anterior`, a do mês anterior; `ligar`, o atalho para a Base. */
function Tabela({ linhas, titulo, total, anterior, ligar }: {
  linhas: Linha[];
  titulo: string;
  total?: number;
  anterior?: { mes: string; valor: (l: Linha) => string };
  ligar?: boolean;
}) {
  const comCodigo = linhas.some((l) => l.codigo);
  return (
    <div className="table-wrap">
      <table className="data-table mapfre-tabela">
        <thead><tr>
          <th>Corretora</th>
          {comCodigo ? <th className="num-col">Código</th> : null}
          <th className="num-col">Lançamentos</th>
          <th className="num-col">{titulo}</th>
          {total !== undefined ? <th>Participação</th> : null}
          {anterior ? <th className="num-col">Em {nomeMes(anterior.mes)}</th> : null}
          {ligar ? <th><span className="sr-only">Ação</span></th> : null}
        </tr></thead>
        <tbody>
          {linhas.map((l, i) => {
            // mês com total zero ou negativo não tem participação que faça sentido
            const parte = total !== undefined && total > 0 && l.valor > 0 ? (l.valor / total) * 100 : null;
            return (
              <tr key={l.chave}>
                <td className="mapfre-nome">
                  {total !== undefined ? <span className="mapfre-pos" aria-hidden="true">{l.posicao ?? i + 1}</span> : null}
                  <span>
                    {l.nome}
                    {l.solto ? <span className="badge badge-warn mapfre-solto">sem corretora no CRM</span> : null}
                  </span>
                </td>
                {comCodigo ? <td className="num-col mapfre-fraco" data-r="codigo">{l.codigo}</td> : null}
                <td className="num-col" data-r="lancamentos" data-unidade={l.lancamentos === 1 ? 'lançamento' : 'lançamentos'}>
                  {formatarInteiro(l.lancamentos)}
                </td>
                <td className="num-col" data-r="valor">
                  <strong className={l.valor < 0 ? 'mapfre-neg' : ''}>{reais(l.valor)}</strong>
                </td>
                {total !== undefined ? (
                  <td data-r="parte">
                    <span className="mapfre-parte">
                      <span className="mapfre-trilho" aria-hidden="true"><span style={{ width: `${Math.min(100, parte ?? 0)}%` }} /></span>
                      <span className="mapfre-pct">{parte !== null ? percentual(parte) : '—'}</span>
                    </span>
                  </td>
                ) : null}
                {anterior ? (
                  <td className="num-col mapfre-fraco" data-r="anterior" data-mes={nomeMes(anterior.mes).slice(0, 3)}>
                    {anterior.valor(l)}
                  </td>
                ) : null}
                {ligar ? (
                  <td className="num-col mapfre-acao">
                    <Link className="btn btn-secondary btn-sm" to="/base-corretores">Ligar a uma corretora</Link>
                  </td>
                ) : null}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function PorCorretora({ mes, antes }: { mes: Mes; antes: Mes | undefined }) {
  const [busca, setBusca] = useState('');
  const [tudo, setTudo] = useState(false);
  const alvo = busca.trim().toLocaleLowerCase('pt-BR');
  const longa = mes.corretoras.length > LISTA_CURTA;
  const achadas: Linha[] = mes.corretoras
    .map((c, i) => ({ chave: c.corretor_id, nome: c.nome, lancamentos: c.lancamentos, valor: c.valor_centavos, posicao: i + 1 }))
    .filter((l) => l.nome.toLocaleLowerCase('pt-BR').includes(alvo));
  const recolher = longa && !tudo && !alvo;
  const linhas = recolher ? achadas.slice(0, LISTA_CURTA) : achadas;
  const valorAntes = (l: Linha) => {
    if (!antes) return 'não enviado';
    const c = antes.corretoras.find((x) => x.corretor_id === l.chave);
    return c ? reais(c.valor_centavos) : 'sem produção';
  };
  return (
    <section className="mapfre-cartao" aria-labelledby="mapfre-ranking">
      <div className="mapfre-cartao-topo">
        <div>
          <h2 id="mapfre-ranking" className="mapfre-titulo">Por corretora</h2>
          <p className="mapfre-sub">
            Da maior para a menor em {nomeMes(mes.mes)}; a participação é sobre o total do mês, que inclui os códigos ainda sem corretora.
          </p>
        </div>
        {longa ? (
          <div className="search-wrap mapfre-busca">
            <span className="search-wrap-icon">{IconSearch}</span>
            <input className="input" type="search" placeholder="Buscar corretora" aria-label="Buscar corretora"
              value={busca} onChange={(e) => setBusca(e.target.value)} />
          </div>
        ) : null}
      </div>
      {linhas.length ? (
        <Tabela linhas={linhas} titulo={`Líquido em ${nomeMes(mes.mes)}`} total={mes.total_centavos}
          anterior={{ mes: mesAnterior(mes.mes), valor: valorAntes }} />
      ) : (
        <p className="mapfre-fraco">{alvo ? 'Nenhuma corretora com esse nome.' : 'Nenhum código deste mês está ligado a uma corretora.'}</p>
      )}
      {longa && !alvo ? (
        <button type="button" className="btn btn-secondary mapfre-mais" aria-expanded={tudo} onClick={() => setTudo((t) => !t)}>
          {tudo ? `Mostrar só as ${LISTA_CURTA} maiores` : `Mostrar as ${formatarInteiro(mes.corretoras.length)} corretoras`}
        </button>
      ) : null}
    </section>
  );
}

function Ver({ ano, setAno, escolhido, setEscolhido, aviso }: {
  ano: number;
  setAno: (a: number) => void;
  escolhido: string | null;
  setEscolhido: (m: string | null) => void;
  aviso: string | null;
}) {
  const [resposta, setResposta] = useState<{ ano: number; dados?: Producao; anterior?: Producao; erro?: string } | null>(null);
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    const c = new AbortController();
    const buscar = (a: number) =>
      apiFetch(`/producao/mapfre?ano=${a}`, { signal: c.signal }).then((r) => r.json() as Promise<Producao>);
    // o ano anterior serve só para comparar janeiro com dezembro
    Promise.all([buscar(ano), buscar(ano - 1)])
      .then(([dados, anterior]) => { if (!c.signal.aborted) setResposta({ ano, dados, anterior }); })
      .catch((e: unknown) => {
        if (c.signal.aborted) return;
        const erro = e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível carregar a produção da MAPFRE.';
        setResposta({ ano, erro });
      });
    return () => c.abort();
  }, [ano, tentativa]);

  const atual = resposta?.ano === ano ? resposta : null;
  const dados = atual?.dados;
  const faltam = dados?.meses_faltantes ?? [];
  const colunas = [...(dados?.meses.map((m) => m.mes) ?? []), ...faltam].sort();
  // mês sem relatório também pode ser o escolhido: a tela explica e leva ao envio
  const vazioEscolhido = escolhido && faltam.includes(escolhido) ? escolhido : null;
  const mes = vazioEscolhido ? undefined : dados?.meses.find((m) => m.mes === escolhido) ?? dados?.meses.at(-1);
  const foco = vazioEscolhido ?? mes?.mes;
  const antes = mes
    ? [...(dados?.meses ?? []), ...(atual?.anterior?.meses ?? [])].find((m) => m.mes === mesAnterior(mes.mes))
    : undefined;
  const topo = Math.max(1, ...(dados?.meses.map((m) => m.total_centavos) ?? []));
  const anos = Array.from({ length: new Date().getFullYear() - PRIMEIRO_ANO + 1 }, (_, i) => new Date().getFullYear() - i);
  const soltos = mes?.sem_corretora ?? [];
  const somaSoltos = soltos.reduce((t, l) => t + l.valor_centavos, 0);
  const diferenca = mes && antes ? mes.total_centavos - antes.total_centavos : null;
  const diferencaPct = diferenca !== null && antes && antes.total_centavos !== 0
    ? (diferenca / Math.abs(antes.total_centavos)) * 100
    : null;
  const enviar = (
    <Link className="btn btn-primary btn-sm" to="/producao/mapfre/enviar">{IconUpload}<span>Enviar relatório</span></Link>
  );

  return (
    <>
      <Topo voltar={<Link className="btn btn-secondary btn-sm" to="/producao">← Trocar seguradora</Link>}>
        <select className="select mapfre-anos" aria-label="Ano" value={ano}
          onChange={(e) => { setAno(Number(e.target.value)); setEscolhido(null); }}>
          {anos.map((a) => <option key={a}>{a}</option>)}
        </select>
        {colunas.length ? (
          <select className="select mapfre-anos" aria-label="Mês" value={foco ?? ''} onChange={(e) => setEscolhido(e.target.value)}>
            {foco ? null : <option value="" disabled>Mês</option>}
            {colunas.map((m) => (
              <option key={m} value={m}>{maiuscula(nomeMes(m))}{faltam.includes(m) ? ' (sem relatório)' : ''}</option>
            ))}
          </select>
        ) : null}
        {enviar}
      </Topo>
      {aviso ? <div className="alert alert-success" role="status">{IconCheck}<span>{aviso}</span></div> : null}
      {atual?.erro ? (
        <ProducaoErro mensagem={atual.erro} onRetry={() => { setResposta(null); setTentativa((t) => t + 1); }} />
      ) : null}
      {!atual ? <ProducaoSkeleton label="Carregando a produção MAPFRE…" /> : null}
      {dados && !colunas.length ? (
        <ProducaoVazio titulo={`Nenhum relatório de ${ano}`}
          descricao="Envie o relatório mensal que a MAPFRE manda por e-mail. Você confere a prévia antes de publicar." />
      ) : null}
      {dados && colunas.length ? (
        <>
          <section className="mapfre-placar" aria-label="Resumo">
            {mes ? (
              <div className="mapfre-placar-mes" key={mes.mes}>
                <p className="mapfre-rotulo">Prêmio líquido em {porExtenso(mes.mes)}</p>
                <Grande texto={reais(mes.total_centavos)} />
                <p className="mapfre-fraco">
                  {plural(mes.lancamentos, 'lançamento', 'lançamentos')} de{' '}
                  {plural(mes.corretoras.length + mes.sem_corretora.length, 'corretora', 'corretoras')}.
                  {' '}Cancelamentos e restituições já descontados.
                </p>
              </div>
            ) : (
              <div className="mapfre-placar-mes" key={vazioEscolhido ?? 'nenhum'}>
                {vazioEscolhido ? (
                  <>
                    <p className="mapfre-rotulo">{maiuscula(porExtenso(vazioEscolhido))}</p>
                    <h2 className="mapfre-vazio-titulo">Este mês ainda não tem relatório</h2>
                    <p className="mapfre-fraco">
                      Nada foi publicado para {nomeMes(vazioEscolhido)}. Envie o relatório que a MAPFRE manda por e-mail:
                      você confere a prévia antes de publicar.
                    </p>
                    <div className="mapfre-botoes">
                      <Link className="btn btn-primary" to={`/producao/mapfre/enviar?mes=${vazioEscolhido.slice(0, 7)}`}>
                        {IconUpload}<span>Enviar o relatório de {nomeMes(vazioEscolhido)}</span>
                      </Link>
                    </div>
                  </>
                ) : <h2 className="mapfre-vazio-titulo">Nenhum mês enviado em {ano}</h2>}
              </div>
            )}
            <div className="mapfre-placar-ano">
              <p className="mapfre-rotulo">Acumulado de {ano}</p>
              <p className="mapfre-ano-valor">{reais(dados.total_centavos)}</p>
              <p className="mapfre-fraco">em {plural(dados.meses_publicados, 'mês enviado', 'meses enviados')}</p>
              {faltam.length ? (
                <span className="badge badge-warn">
                  {IconWarning}
                  <span>{faltam.length === 1 ? 'Falta o relatório de' : 'Faltam os relatórios de'} {lista(faltam.map(nomeMes))}</span>
                </span>
              ) : null}
            </div>
          </section>

          {mes ? (
            <section className="mapfre-indicadores" aria-label="Indicadores do mês">
              <Indicador rotulo={`Contra ${nomeMes(mesAnterior(mes.mes))}`}
                sub={diferenca !== null && antes ? `${nomeMes(antes.mes)}: ${reais(antes.total_centavos)}` : 'Só se compara com mês que tem relatório.'}>
                {diferenca !== null ? (
                  <span className={diferenca < 0 ? 'mapfre-neg' : diferenca > 0 ? 'mapfre-pos-valor' : ''}>
                    {comSinal(diferenca)}{diferencaPct !== null ? ` (${diferenca > 0 ? '+' : ''}${percentual(diferencaPct)})` : ''}
                  </span>
                ) : <span className="mapfre-fraco">{nomeMes(mesAnterior(mes.mes))} não enviado</span>}
              </Indicador>
              <Indicador rotulo="Corretoras do CRM com produção"
                sub={`${plural(mes.lancamentos, 'lançamento', 'lançamentos')} no mês`}>
                {formatarInteiro(mes.corretoras.length)}
              </Indicador>
              <Indicador rotulo="Sem corretora no CRM"
                sub={soltos.length ? 'Contam no total do mês; ligue o código.' : 'Todos os códigos estão ligados.'}>
                {soltos.length ? `${plural(soltos.length, 'código', 'códigos')} · ${reais(somaSoltos)}` : 'Nenhum'}
              </Indicador>
            </section>
          ) : null}

          <section className="mapfre-cartao" aria-labelledby="mapfre-evolucao">
            <div className="mapfre-cartao-topo">
              <div>
                <h2 id="mapfre-evolucao" className="mapfre-titulo">Evolução mês a mês</h2>
                <p className="mapfre-sub">Prêmio líquido de cada mês de {ano}. Escolha um mês para ver as corretoras.
                  {faltam.length ? ' Mês tracejado não tem relatório.' : ''}</p>
              </div>
            </div>
            <div className="mapfre-meses" role="group" aria-label="Escolher o mês">
              {colunas.map((m) => {
                const total = dados.meses.find((x) => x.mes === m)?.total_centavos;
                const falta = total === undefined;
                return (
                  <button key={m} type="button" aria-pressed={m === foco} className={falta ? 'falta' : ''}
                    aria-label={`${porExtenso(m)}: ${falta ? 'falta o relatório' : reais(total)}`}
                    onClick={() => setEscolhido(m)}>
                    <small>{falta ? 'falta' : curto(total)}</small>
                    <span className="mapfre-coluna">
                      <span style={{ height: falta ? '100%' : `${Math.max(2, (total / topo) * 100)}%` }} />
                    </span>
                    <b>{nomeMes(m).slice(0, 3)}</b>
                  </button>
                );
              })}
            </div>
          </section>
        </>
      ) : null}
      {mes ? <PorCorretora key={mes.mes} mes={mes} antes={antes} /> : null}
      {soltos.length ? (
        <section className="mapfre-cartao" aria-labelledby="mapfre-sem">
          <div>
            <h2 id="mapfre-sem" className="mapfre-titulo">Ainda sem corretora no CRM</h2>
            <p className="mapfre-sub">Já contam no total do mês. Depois de ligar o código uma vez, ele vale para todos os meses.</p>
          </div>
          <Tabela ligar titulo={`Líquido em ${nomeMes(mes!.mes)}`}
            linhas={[...soltos].sort((a, b) => b.valor_centavos - a.valor_centavos)
              .map((l) => ({ chave: l.codigo, nome: l.nome, codigo: l.codigo, lancamentos: l.lancamentos, valor: l.valor_centavos }))} />
        </section>
      ) : null}
    </>
  );
}

interface Recusa {
  titulo: string;
  motivo: string;
  fazer: string;
  /** O envio pode ter chegado ao servidor: não dá para prometer que nada foi gravado. */
  incerto?: boolean;
  refazer?: boolean;
}

const OUTRO_MES = /são de (\p{L}+)\/(\d{4}), mas o mês escolhido é (\p{L}+)\/(\d{4})/u;

function recusaDe(e: unknown, publicando: boolean): Recusa {
  const status = e instanceof ApiError ? e.status : 0;
  const detalhe = e instanceof ApiError ? e.detail : undefined;
  if (status === 409) {
    return { titulo: 'A prévia ficou desatualizada', motivo: detalhe ?? 'O relatório vigente mudou.', fazer: 'Refaça a prévia e confira os números antes de publicar.', refazer: true };
  }
  if (status === 422 && detalhe) {
    const outro = OUTRO_MES.exec(detalhe);
    if (outro) {
      const [, de = '', anoDe, para = '', anoPara] = outro;
      const comAno = anoDe !== anoPara;
      return {
        titulo: `Este arquivo é de ${de}${comAno ? ` de ${anoDe}` : ''}, não de ${para}${comAno ? ` de ${anoPara}` : ''}`,
        motivo: `As datas de emissão são de ${de} de ${anoDe}.`,
        fazer: `Peça à MAPFRE o relatório de ${para} e envie de novo. Se o arquivo for mesmo o de ${de}, troque o mês acima.`,
      };
    }
    return { titulo: 'O arquivo não foi aceito', motivo: detalhe, fazer: 'Corrija o arquivo ou o mês e envie de novo.' };
  }
  if (status === 413) {
    return { titulo: 'O arquivo é grande demais', motivo: 'O limite é de 20 MB.', fazer: 'Envie só o relatório de um mês.' };
  }
  if (status === 403) {
    return { titulo: 'Sem permissão para enviar', motivo: 'Só o perfil gestor envia o relatório.', fazer: 'Entre de novo com um perfil gestor.' };
  }
  if (publicando) {
    return { titulo: 'Não deu para confirmar a publicação', motivo: 'O servidor não respondeu como esperado.', fazer: 'Volte à produção e confira o mês antes de enviar de novo.', incerto: true };
  }
  return { titulo: 'O servidor não conseguiu ler o arquivo', motivo: 'Houve uma falha no servidor ou na conexão.', fazer: 'Tente de novo em instantes: escolha o arquivo outra vez.' };
}

function Envio({ publicado, mesInicial }: { publicado: (p: Publicacao) => void; mesInicial: string }) {
  const [mes, setMes] = useState(mesInicial);
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [previa, setPrevia] = useState<Previa | null>(null);
  const [recusa, setRecusa] = useState<Recusa | null>(null);
  const [ocupado, setOcupado] = useState<'lendo' | 'publicando' | null>(null);
  const entrada = useRef<HTMLInputElement>(null);
  const pedido = useRef<AbortController | null>(null);

  useEffect(() => () => pedido.current?.abort(), []);

  function corpo(a: File, m: string) {
    const f = new FormData();
    f.append('arquivo', a);
    if (m) f.append('mes', m.slice(0, 7));
    return f;
  }

  function ler(a: File, m: string) {
    pedido.current?.abort();
    const c = new AbortController();
    pedido.current = c;
    setPrevia(null);
    setRecusa(null);
    setOcupado('lendo');
    apiFetch('/producao/mapfre/previa', { method: 'POST', body: corpo(a, m), signal: c.signal })
      .then((r) => r.json() as Promise<Previa>)
      .then((p) => {
        if (c.signal.aborted) return;
        setPrevia(p);
        setMes(p.mes);
        setOcupado(null);
      })
      .catch((e: unknown) => {
        if (c.signal.aborted) return;
        // sem mês escolhido, o mês sugerido só aparece no texto da recusa
        const outro = e instanceof ApiError ? OUTRO_MES.exec(e.detail ?? '') : null;
        if (outro) {
          const n = NOMES.indexOf(outro[3] ?? '') + 1;
          if (n) setMes(`${outro[4]}-${String(n).padStart(2, '0')}-01`);
        }
        setRecusa(recusaDe(e, false));
        setOcupado(null);
      });
  }

  function publicar() {
    if (!arquivo || !previa) return;
    const f = corpo(arquivo, previa.mes);
    f.append('sha256', previa.sha256);
    if (previa.substitui) f.append('substitui', previa.substitui);
    setOcupado('publicando');
    setRecusa(null);
    apiFetch('/producao/mapfre/relatorios', { method: 'POST', body: f })
      .then((r) => r.json() as Promise<Publicacao>)
      .then(publicado)
      .catch((e: unknown) => {
        setPrevia(null);
        setRecusa(recusaDe(e, true));
        setOcupado(null);
      });
  }

  function descartar() {
    pedido.current?.abort();
    setArquivo(null);
    setPrevia(null);
    setRecusa(null);
    setMes('');
    setOcupado(null);
    if (entrada.current) entrada.current.value = '';
  }

  const semCorretora = previa?.linhas.filter((l) => !l.corretor_id) ?? [];
  const somaSoltos = semCorretora.reduce((t, l) => t + l.valor_centavos, 0);
  const meses = mesesParaEnvio();
  if (mes && !meses.includes(mes)) meses.push(mes);
  const passo = previa ? 3 : arquivo ? 2 : 1;

  return (
    <>
      <Topo voltar={<Link className="btn btn-secondary btn-sm" to="/producao/mapfre">← Voltar à produção</Link>} />
      <ol className="mapfre-passos" aria-label="Etapas do envio">
        {['Escolher mês e arquivo', 'Ler o arquivo', 'Conferir e publicar'].map((t, i) => (
          <li key={t} aria-current={passo === i + 1 ? 'step' : undefined} className={passo > i + 1 ? 'feito' : ''}>
            <b>{i + 1}</b><span>{t}</span>
          </li>
        ))}
      </ol>
      <section className="mapfre-cartao" aria-label="Arquivo a enviar">
        <div className="mapfre-escolha">
          <label className="field"><span className="field-label">Mês do relatório</span>
            <select className="select" value={mes} disabled={ocupado === 'publicando'}
              onChange={(e) => { setMes(e.target.value); if (arquivo) ler(arquivo, e.target.value); }}>
              <option value="">Pelo nome do arquivo</option>
              {meses.map((m) => <option key={m} value={m}>{maiuscula(porExtenso(m))}</option>)}
            </select>
          </label>
          <div className="mapfre-arquivo">
            <span className="field-label">Arquivo</span>
            <div>
              <strong>{arquivo?.name ?? 'Excel (.xlsx ou .xls), até 20 MB'}</strong>
              <button type="button" className="btn btn-secondary btn-sm" disabled={ocupado === 'publicando'}
                onClick={() => entrada.current?.click()}>
                {arquivo ? 'Trocar arquivo' : 'Escolher arquivo'}
              </button>
              <input ref={entrada} type="file" accept=".xlsx,.xls" hidden aria-label="Arquivo do relatório"
                onChange={(e) => {
                  const a = e.target.files?.[0];
                  e.target.value = '';
                  if (!a) return;
                  // no primeiro arquivo vale o mês já escolhido; na troca, o mês era do arquivo anterior
                  const m = arquivo ? '' : mes;
                  setArquivo(a);
                  setMes(m);
                  ler(a, m);
                }} />
            </div>
          </div>
        </div>
      </section>

      {ocupado === 'lendo' ? <ProducaoSkeleton label="Lendo o arquivo…" /> : null}

      {recusa ? (
        <section className="mapfre-cartao mapfre-recusa" role="alert">
          <h2>{IconAlert}<span>{recusa.titulo}</span></h2>
          <p>{recusa.motivo}{recusa.incerto ? '' : ' Nada foi gravado.'}</p>
          <p>{recusa.fazer}</p>
          {recusa.refazer && arquivo ? (
            <div className="mapfre-botoes">
              <button type="button" className="btn btn-secondary" onClick={() => ler(arquivo, mes)}>Refazer a prévia</button>
            </div>
          ) : null}
        </section>
      ) : null}

      {previa ? (
        <>
          <section className="mapfre-placar mapfre-previa" aria-label="Prévia">
            <div className="mapfre-placar-mes">
              <p className="mapfre-rotulo">Prévia de {porExtenso(previa.mes)}</p>
              <Grande texto={reais(previa.total_centavos)} />
              <p className="mapfre-fraco">
                {plural(previa.lancamentos, 'lançamento', 'lançamentos')} de{' '}
                {plural(previa.linhas.length, 'código de corretora', 'códigos de corretora')}. Nada foi gravado ainda.
              </p>
            </div>
            <ul className="mapfre-checagem">
              {previa.total_atual_centavos !== null && previa.diferenca_centavos !== null ? (
                <li className="aviso">{IconWarning}<span>
                  {maiuscula(nomeMes(previa.mes))} já está publicado com {reais(previa.total_atual_centavos)}. A diferença é
                  de {previa.diferenca_centavos > 0 ? '+' : ''}{reais(previa.diferenca_centavos)}. Ao publicar, o novo passa a
                  valer e o anterior fica no histórico.
                </span></li>
              ) : null}
              {previa.conferencias.map((t) => <li key={t} className="ok">{IconCheck}<span>{t}</span></li>)}
              {previa.avisos.map((t, i) => <li key={`${i}-${t}`} className="aviso">{IconWarning}<span>{t}</span></li>)}
              {semCorretora.length ? (
                <li className="aviso">{IconWarning}<span>
                  {plural(semCorretora.length, 'código ainda sem corretora', 'códigos ainda sem corretora')} no CRM, somando{' '}
                  {reais(somaSoltos)}. Entram no total e você liga depois.
                </span></li>
              ) : null}
            </ul>
          </section>
          <section className="mapfre-cartao" aria-labelledby="mapfre-confira">
            <div>
              <h2 id="mapfre-confira" className="mapfre-titulo">Confira por corretora</h2>
              <p className="mapfre-sub">É isto que entra em {porExtenso(previa.mes)}, da maior para a menor.</p>
            </div>
            <Tabela titulo="Líquido" total={previa.total_centavos}
              linhas={[...previa.linhas].sort((a, b) => b.valor_centavos - a.valor_centavos)
                .map((l) => ({ chave: l.codigo, nome: l.nome, codigo: l.codigo, lancamentos: l.lancamentos, valor: l.valor_centavos, solto: !l.corretor_id }))} />
          </section>
          <div className="mapfre-barra" role="group" aria-label="Decisão">
            <p className="mapfre-fraco">
              {previa.substitui ? 'Vai substituir o relatório publicado.' : `Vai publicar ${porExtenso(previa.mes)}.`}
            </p>
            <div className="mapfre-botoes">
              <button type="button" className="btn btn-primary" disabled={ocupado !== null} onClick={publicar}>
                {ocupado === 'publicando' ? 'Publicando…' : `Publicar ${porExtenso(previa.mes)}`}
              </button>
              <button type="button" className="btn btn-secondary" disabled={ocupado !== null} onClick={descartar}>
                Descartar
              </button>
            </div>
          </div>
        </>
      ) : null}
    </>
  );
}

export function MapfrePage() {
  useDocumentTitle('Produção · MAPFRE');
  const { user } = useAuth();
  const { location, navigate } = useRouter();
  // o ano do último mês encerrado: em janeiro, é o ano passado
  const [ano, setAno] = useState(() => {
    const hoje = new Date();
    return hoje.getFullYear() - (hoje.getMonth() === 0 ? 1 : 0);
  });
  const [escolhido, setEscolhido] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const enviando = /\/enviar\/?$/.test(location.pathname);
  // o atalho de um mês sem relatório chega com ?mes=AAAA-MM
  const pedido = new URLSearchParams(location.search).get('mes');
  const mesInicial = pedido && /^\d{4}-(0[1-9]|1[0-2])$/.test(pedido) ? `${pedido}-01` : '';

  if (user && !podeVerMapfre(user.papel)) {
    return (
      <AppShell sectionTitle="Produção">
        <ProducaoAcessoRestrito mensagem="Esta área está disponível apenas para o perfil gestor." />
      </AppShell>
    );
  }

  function publicado(p: Publicacao) {
    setAno(Number(p.mes.slice(0, 4)));
    setEscolhido(p.mes);
    setAviso(p.status === 'ja_publicado'
      ? `O relatório de ${porExtenso(p.mes)} já estava publicado com esses valores. Nada mudou.`
      : `Relatório de ${porExtenso(p.mes)} publicado.`);
    navigate('/producao/mapfre');
  }

  return (
    <AppShell sectionTitle="Produção" wide>
      <div className="mapfre-pagina">
        {enviando
          ? <Envio publicado={publicado} mesInicial={mesInicial} />
          : <Ver ano={ano} setAno={setAno} escolhido={escolhido} setEscolhido={setEscolhido} aviso={aviso} />}
      </div>
    </AppShell>
  );
}
