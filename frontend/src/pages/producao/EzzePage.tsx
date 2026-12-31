import { type ReactNode, useEffect, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconCheck, IconSearch, IconWarning } from '../../components/Icons';
import { Numero } from '../../components/comum/Numero';
import { ProducaoAcessoRestrito, ProducaoErro, ProducaoSkeleton, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link } from '../../router';
import { formatarDataHora } from '../../utils/documentos';
import { formatarInteiro, podeVerEzze } from '../../utils/producaoFormat';
import { reais } from '../metas/api';
import './EzzePage.css';

type Producao = components['schemas']['ProducaoEzze'];
type Mes = components['schemas']['MesEzze'];
type NumeroEzze = components['schemas']['NumeroEzze'];
type LinhaEzze = components['schemas']['LinhaEzze'];

// shortcut: carga inicial começa em 2026 (spec 060).
const PRIMEIRO_ANO = 2026;
const NOMES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
const LISTA_CURTA = 10;

const FALHAS: Record<string, string> = {
  navegador_sem_login: 'o navegador do robô não está logado no portal da Ezze',
  captcha_no_portal: 'o portal pediu captcha',
  chrome_ocupado: 'o navegador estava ocupado com outro robô',
  formato_novo: 'o portal mudou e a coleta precisa de ajuste',
  tempo_esgotado: 'o portal demorou demais para responder',
  erro_portal: 'o portal respondeu com erro',
  paginacao_incompleta: 'a paginação da lista veio incompleta',
  portal_vazio: 'o portal veio vazio em um período que já tinha apólices',
  resposta_faltando: 'faltou uma resposta obrigatória do portal',
  apolice_repetida: 'o portal repetiu uma apólice entre páginas',
  valor_ilegivel: 'o portal retornou um valor ilegível',
  data_ilegivel: 'o portal retornou uma data ilegível',
  conferencia_diferente: 'a conferência do pacote não bateu',
  conhecidas_desatualizadas: 'o arquivo de apólices conhecidas ficou desatualizado',
  conhecidas_nao_gravadas: 'não foi possível atualizar a lista de apólices conhecidas',
  pacote_antigo: 'o pacote é mais antigo que uma coleta já gravada',
  pacote_invalido: 'o pacote da coleta veio inválido',
  pacote_ilegivel: 'não foi possível ler o arquivo da coleta',
  arquivo_inseguro: 'o arquivo de leitura falhou na checagem de segurança',
  arquivo_formato: 'o arquivo de apólices conhecidas veio em formato inválido',
  interrompida: 'a coleta foi interrompida antes de terminar',
  sem_pacote: 'nenhum pacote novo foi gerado na rodada',
  falha_banco: 'houve falha ao gravar no banco de dados',
  falha_na_gravacao: 'houve falha ao gravar os dados da coleta',
  falha_na_coleta: 'a coleta foi interrompida por uma falha',
  falha_no_arquivo: 'não foi possível salvar o arquivo da coleta',
};

const motivoFalha = (codigo: string | null) =>
  codigo && Object.hasOwn(FALHAS, codigo) ? FALHAS[codigo] : 'a coleta não terminou como esperado';

const nomeMes = (mes: string) => NOMES[Number(mes.slice(5, 7)) - 1] ?? mes;
const porExtenso = (mes: string) => `${nomeMes(mes)} de ${mes.slice(0, 4)}`;
const maiuscula = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
const plural = (n: number, um: string, varios: string) => `${formatarInteiro(n)} ${Math.abs(n) === 1 ? um : varios}`;
const percentual = (p: number) => `${p.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
const comSinal = (texto: string, n: number) => (n > 0 ? `+${texto}` : texto);
const queVale = (l: LinhaEzze): NumeroEzze => l.fechado ?? l.atual;

const curto = (c: number) => {
  const mil = Math.round(c / 100000);
  if (mil === 0 && c !== 0) return reais(c);
  return `${formatarInteiro(mil)} mil`;
};

const temAjuste = (a: NumeroEzze | null, comLiquido = true) =>
  a !== null &&
  (a.apolices !== 0 || a.endossos !== 0 || a.valor_total_centavos !== 0 || (comLiquido && a.liquido_centavos !== 0));

function semMovimento(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function Grande({ texto }: { texto: string }) {
  return <span className="ezze-grande">{semMovimento() ? texto : <Numero texto={texto} />}</span>;
}

function Topo({ children }: { children?: ReactNode }) {
  return (
    <div className="p1-seg-header">
      <div className="p1-seg-title-wrap">
        <span className="seg-logo-plate seg-logo-plate-sm ezze-logo-plate">
          <img src="/seguradoras/ezze.svg" alt="Ezze" />
        </span>
        <div>
          <h1 className="p1-seg-brand-title">Produção · Ezze</h1>
          <p className="p1-seg-brand-desc">
            Apólices e endossos do Portal do Corretor e do Cotador Auto.
          </p>
        </div>
      </div>
      <div className="p1-seg-actions">
        <Link className="btn btn-secondary btn-sm" to="/producao">
          ← Trocar seguradora
        </Link>
        {children}
      </div>
    </div>
  );
}

function SituacaoMes({ mes }: { mes: Mes }) {
  if (mes.aberto) {
    const terminou = new Date() >= new Date(Number(mes.mes.slice(0, 4)), Number(mes.mes.slice(5, 7)), 1);
    return (
      <span className="badge badge-info">
        {terminou ? 'Mês aberto · fecha no 5º dia útil' : 'Mês aberto'}
      </span>
    );
  }
  if (!mes.fechado_em) {
    return (
      <span className="badge badge-warn">
        {IconWarning}
        <span>Sem fechamento · nenhuma coleta fechou este mês</span>
      </span>
    );
  }
  const quando = formatarDataHora(mes.fechado_em);
  return mes.fechado_depois_do_prazo ? (
    <span className="badge badge-warn">
      {IconWarning}
      <span>Fechado depois do prazo, em {quando}</span>
    </span>
  ) : (
    <span className="badge badge-success">
      {IconCheck}
      <span>Fechado em {quando}</span>
    </span>
  );
}

function AjusteLinha({ linha, comLiquido = true }: { linha: LinhaEzze; comLiquido?: boolean }) {
  if (!linha.fechado || !temAjuste(linha.ajuste, comLiquido) || !linha.ajuste) return null;
  const a = linha.ajuste;
  const valor = comLiquido ? a.liquido_centavos : a.valor_total_centavos;
  const atual = comLiquido ? linha.atual.liquido_centavos : linha.atual.valor_total_centavos;
  // Só o portal ou as contagens mudaram: "ajuste R$ 0,00" esconderia o que mudou.
  if (valor === 0) {
    const mudou = [
      a.valor_total_centavos ? `portal ${comSinal(reais(a.valor_total_centavos), a.valor_total_centavos)}` : null,
      a.apolices ? comSinal(plural(a.apolices, 'apólice', 'apólices'), a.apolices) : null,
      a.endossos ? comSinal(plural(a.endossos, 'endosso', 'endossos'), a.endossos) : null,
    ].filter(Boolean);
    return <span className="ezze-ajuste-inline">ajuste: {mudou.join(' · ')}</span>;
  }
  return (
    <span className="ezze-ajuste-inline">
      ajuste {comSinal(reais(valor), valor)} · atual {reais(atual)}
    </span>
  );
}

function PorCorretora({ mes }: { mes: Mes }) {
  const [busca, setBusca] = useState('');
  const [tudo, setTudo] = useState(false);
  const alvo = busca.trim().toLocaleLowerCase('pt-BR');
  const totalMes = queVale(mes).liquido_centavos;

  const ordenadas = [...mes.corretoras].sort((a, b) => {
    const diff = queVale(b).liquido_centavos - queVale(a).liquido_centavos;
    if (diff !== 0) return diff;
    const diffAtual = b.atual.liquido_centavos - a.atual.liquido_centavos;
    return diffAtual !== 0 ? diffAtual : a.nome.localeCompare(b.nome, 'pt-BR');
  });

  const longa = ordenadas.length > LISTA_CURTA;
  const achadas = ordenadas
    .map((c, i) => ({ ...c, posicao: i + 1 }))
    .filter((c) => c.nome.toLocaleLowerCase('pt-BR').includes(alvo));
  const recolher = longa && !tudo && !alvo;
  const linhas = recolher ? achadas.slice(0, LISTA_CURTA) : achadas;

  return (
    <section className="ezze-cartao" aria-labelledby="ezze-ranking">
      <div className="ezze-cartao-topo">
        <div>
          <h2 id="ezze-ranking" className="ezze-titulo">Por corretora</h2>
          <p className="ezze-sub">
            Do maior líquido para o menor em {nomeMes(mes.mes)}. Corretoras no CRM, Ainda sem corretora no CRM e Líder a conferir somam o total do mês.
          </p>
        </div>
        {ordenadas.length > 0 ? (
          <div className="search-wrap ezze-busca">
            <span className="search-wrap-icon">{IconSearch}</span>
            <input
              className="input"
              type="search"
              placeholder="Buscar corretora"
              aria-label="Buscar corretora"
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
            />
          </div>
        ) : null}
      </div>

      {linhas.length ? (
        <div className="table-wrap">
          <table className="data-table ezze-tabela">
            <thead>
              <tr>
                <th>Corretora</th>
                <th className="num-col">Apólices</th>
                <th className="num-col">Endossos</th>
                <th className="num-col">Valor no portal (com IOF)</th>
                <th className="num-col">Líquido</th>
                <th>Participação</th>
              </tr>
            </thead>
            <tbody>
              {linhas.map((c) => {
                const v = queVale(c);
                const parte = totalMes > 0 && v.liquido_centavos > 0 ? (v.liquido_centavos / totalMes) * 100 : null;
                return (
                  <tr key={c.corretor_id}>
                    <td className="ezze-nome">
                      <span className="ezze-pos" aria-hidden="true">{c.posicao}</span>
                      <span className="ezze-nome-wrap">{c.nome}</span>
                    </td>
                    <td className="num-col" data-r="apolices" data-unidade={v.apolices === 1 ? 'apólice' : 'apólices'}>
                      {formatarInteiro(v.apolices)}
                    </td>
                    <td className="num-col" data-r="endossos" data-unidade={v.endossos === 1 ? 'endosso' : 'endossos'}>
                      {formatarInteiro(v.endossos)}
                    </td>
                    <td className="num-col" data-r="portal">
                      {reais(v.valor_total_centavos)}
                    </td>
                    <td className="num-col" data-r="liquido">
                      <span className="ezze-valor-celula">
                        <strong className={v.liquido_centavos < 0 ? 'ezze-neg' : ''}>{reais(v.liquido_centavos)}</strong>
                        <AjusteLinha linha={c} />
                      </span>
                    </td>
                    <td data-r="parte">
                      <span className="ezze-parte">
                        <span className="ezze-trilho" aria-hidden="true">
                          <span style={{ width: `${Math.min(100, parte ?? 0)}%` }} />
                        </span>
                        <span className="ezze-pct">{parte !== null ? percentual(parte) : '—'}</span>
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="ezze-fraco">
          {alvo ? 'Nenhuma corretora com esse nome.' : 'Nenhuma corretora ligada neste mês.'}
        </p>
      )}

      {longa && !alvo ? (
        <button
          type="button"
          className="btn btn-secondary ezze-mais"
          aria-expanded={tudo}
          onClick={() => setTudo((v) => !v)}
        >
          {tudo ? `Mostrar só as ${LISTA_CURTA} maiores` : `Mostrar as ${formatarInteiro(ordenadas.length)} corretoras`}
        </button>
      ) : null}
    </section>
  );
}

function SemCorretora({ mes }: { mes: Mes }) {
  if (!mes.sem_corretora.length) return null;
  // A API pode ocultar ou mascarar códigos. A posição na resposta distingue as linhas do mês.
  const ordenadas = mes.sem_corretora.map((linha, indice) => ({ ...linha, indice })).sort((a, b) => {
    const diff = queVale(b).liquido_centavos - queVale(a).liquido_centavos;
    return diff !== 0 ? diff : b.atual.liquido_centavos - a.atual.liquido_centavos;
  });

  return (
    <section className="ezze-cartao" aria-labelledby="ezze-sem">
      <div>
        <h2 id="ezze-sem" className="ezze-titulo">Ainda sem corretora no CRM</h2>
        <p className="ezze-sub">
          Essas apólices entram no total do mês. Para o Portal do Corretor, o CRM aplica o vínculo pelo código em uma nova coleta gravada.
          O Cotador Auto procura uma correspondência única pelo nome, razão social ou apelido aprovado em uma nova carga.
        </p>
      </div>
      <div className="table-wrap">
        <table className="data-table ezze-tabela">
          <thead>
            <tr>
              <th>Código</th>
              <th>Portal</th>
              <th className="num-col">Documentos</th>
              <th className="num-col">Valor no portal (com IOF)</th>
              <th className="num-col">Líquido</th>
            </tr>
          </thead>
          <tbody>
            {ordenadas.map((l) => {
              const v = queVale(l);
              const rotuloCodigo = l.codigo_pf ? 'pessoa física' : (l.codigo ?? '—');
              const rotuloPortal = l.fonte === 'cotador' ? 'Cotador Auto' : 'Portal do Corretor';
              return (
                <tr key={`${mes.mes}-${l.indice}`}>
                  <td className="ezze-nome">
                    <span className="ezze-nome-wrap">
                      {rotuloCodigo}
                      {l.codigo_pf ? <span className="badge badge-neutral">código oculto</span> : null}
                    </span>
                  </td>
                  <td data-r="fonte">{rotuloPortal}</td>
                  <td className="num-col" data-r="docs">
                    {plural(v.apolices, 'apólice', 'apólices')} · {plural(v.endossos, 'endosso', 'endossos')}
                  </td>
                  <td className="num-col" data-r="portal">{reais(v.valor_total_centavos)}</td>
                  <td className="num-col" data-r="liquido">
                    <span className="ezze-valor-celula">
                      <strong className={v.liquido_centavos < 0 ? 'ezze-neg' : ''}>{reais(v.liquido_centavos)}</strong>
                      <AjusteLinha linha={l} />
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function LiderAConferir({ mes }: { mes: Mes }) {
  const linha = mes.lider_a_conferir;
  if (!linha) return null;
  const v = queVale(linha);

  return (
    <section className="ezze-cartao" aria-labelledby="ezze-lider">
      <div>
        <h2 id="ezze-lider" className="ezze-titulo">Líder a conferir</h2>
        <p className="ezze-sub">
          Apólices sem líder único definido na assessoria. Somam no total do mês junto com as corretoras e os códigos sem corretora.
        </p>
      </div>
      <div className="ezze-grupo-item">
        <dl className="ezze-grupo-nums ezze-lider-nums">
          <div>
            <dt>Líquido</dt>
            <dd className={v.liquido_centavos < 0 ? 'ezze-neg' : ''}>{reais(v.liquido_centavos)}</dd>
          </div>
          <div>
            <dt>Valor no portal (com IOF)</dt>
            <dd>{reais(v.valor_total_centavos)}</dd>
          </div>
          <div>
            <dt>Apólices</dt>
            <dd>{formatarInteiro(v.apolices)}</dd>
          </div>
          <div>
            <dt>Endossos</dt>
            <dd>{formatarInteiro(v.endossos)}</dd>
          </div>
        </dl>
        <AjusteLinha linha={linha} />
      </div>
    </section>
  );
}

function ForaDoTotal({ mes }: { mes: Mes }) {
  if (!mes.transporte && !mes.a_parte && !mes.boleto_a_conferir) return null;

  return (
    <section className="ezze-cartao" aria-labelledby="ezze-fora-total">
      <div>
        <h2 id="ezze-fora-total" className="ezze-titulo">Fora do total</h2>
        <p className="ezze-sub">
          Produção separada por regra de negócio: não entra no total do mês.
        </p>
      </div>
      <div className="ezze-grupos-grid">
        {mes.transporte ? (
          <article className="ezze-grupo-item" aria-label="Transporte">
            <h3>Transporte</h3>
            <p className="ezze-grupo-nota">RCTR-C, RC-DC e demais ramos de transporte. Não entra no total.</p>
            <dl className="ezze-grupo-nums">
              <div className="ezze-grupo-span">
                <dt>Valor no portal (com IOF)</dt>
                <dd>{reais(queVale(mes.transporte).valor_total_centavos)}</dd>
              </div>
              <div>
                <dt>Apólices</dt>
                <dd>{formatarInteiro(queVale(mes.transporte).apolices)}</dd>
              </div>
              <div>
                <dt>Endossos</dt>
                <dd>{formatarInteiro(queVale(mes.transporte).endossos)}</dd>
              </div>
            </dl>
            <AjusteLinha linha={mes.transporte} comLiquido={false} />
          </article>
        ) : null}

        {mes.a_parte ? (
          <article className="ezze-grupo-item" aria-label="Pessoas e habitacional">
            <h3>Pessoas e habitacional</h3>
            <p className="ezze-grupo-nota">Vida, acidentes, prestamista e habitacional. Não entra no total.</p>
            <dl className="ezze-grupo-nums">
              <div className="ezze-grupo-span">
                <dt>Valor no portal (com IOF)</dt>
                <dd>{reais(queVale(mes.a_parte).valor_total_centavos)}</dd>
              </div>
              <div>
                <dt>Apólices</dt>
                <dd>{formatarInteiro(queVale(mes.a_parte).apolices)}</dd>
              </div>
              <div>
                <dt>Endossos</dt>
                <dd>{formatarInteiro(queVale(mes.a_parte).endossos)}</dd>
              </div>
            </dl>
            <AjusteLinha linha={mes.a_parte} comLiquido={false} />
          </article>
        ) : null}

        {mes.boleto_a_conferir ? (
          <article className="ezze-grupo-item" aria-label="Boleto a conferir">
            <h3>Boleto a conferir</h3>
            <p className="ezze-grupo-nota">O líquido inclui juros; não entra no total.</p>
            <dl className="ezze-grupo-nums">
              <div>
                <dt>Líquido (com juros)</dt>
                <dd>{reais(queVale(mes.boleto_a_conferir).liquido_centavos)}</dd>
              </div>
              <div>
                <dt>Valor no portal (com IOF)</dt>
                <dd>{reais(queVale(mes.boleto_a_conferir).valor_total_centavos)}</dd>
              </div>
              <div>
                <dt>Apólices</dt>
                <dd>{formatarInteiro(queVale(mes.boleto_a_conferir).apolices)}</dd>
              </div>
              <div>
                <dt>Endossos</dt>
                <dd>{formatarInteiro(queVale(mes.boleto_a_conferir).endossos)}</dd>
              </div>
            </dl>
            <AjusteLinha linha={mes.boleto_a_conferir} />
          </article>
        ) : null}
      </div>
    </section>
  );
}

function ConferenciasMes({ mes }: { mes: Mes }) {
  const itens = [
    { chave: 'canceladas_cotador', rotulo: 'Canceladas', valor: mes.canceladas_cotador },
    { chave: 'situacao_cotador_a_conferir', rotulo: 'Situação a conferir', valor: mes.situacao_cotador_a_conferir },
    { chave: 'apolices_fora', rotulo: 'Fora por decisão', valor: mes.apolices_fora },
    { chave: 'endossos_divergentes', rotulo: 'Endossos divergentes', valor: mes.endossos_divergentes },
    { chave: 'apolices_a_conferir', rotulo: 'Apólices a conferir', valor: mes.apolices_a_conferir },
    { chave: 'apolices_fora_da_lista', rotulo: 'Fora da lista', valor: mes.apolices_fora_da_lista },
  ].filter((i) => i.valor > 0);

  if (!itens.length) return null;

  return (
    <section className="ezze-cartao" aria-labelledby="ezze-contagens">
      <div>
        <h2 id="ezze-contagens" className="ezze-titulo">Conferências do mês</h2>
        <p className="ezze-sub">Contagens calculadas a partir dos dados atuais do mês.</p>
      </div>
      <div className="ezze-contagens">
        {itens.map((item) => (
          <div key={item.chave} className="ezze-contagem">
            <span className="ezze-contagem-rotulo">{item.rotulo}</span>
            <strong className="ezze-contagem-valor">{formatarInteiro(item.valor)}</strong>
          </div>
        ))}
      </div>
    </section>
  );
}

export function EzzePage() {
  useDocumentTitle('Produção · Ezze');
  const { user } = useAuth();
  const gestor = podeVerEzze(user?.papel);
  const anoAtual = Math.max(new Date().getFullYear(), PRIMEIRO_ANO);
  const [ano, setAno] = useState(anoAtual);
  const [escolhido, setEscolhido] = useState<string | null>(null);
  const [resposta, setResposta] = useState<{ ano: number; dados?: Producao; erro?: string } | null>(null);
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    if (!gestor) return;
    const c = new AbortController();
    apiFetch(`/producao/ezze?ano=${ano}`, { signal: c.signal })
      .then((r) => r.json() as Promise<Producao>)
      .then((dados) => { if (!c.signal.aborted) setResposta({ ano, dados }); })
      .catch((e: unknown) => {
        if (c.signal.aborted) return;
        const erro = e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível carregar a produção da Ezze.';
        setResposta({ ano, erro });
      });
    return () => c.abort();
  }, [gestor, ano, tentativa]);

  if (user && !gestor) {
    return (
      <AppShell sectionTitle="Produção">
        <ProducaoAcessoRestrito mensagem="Esta área está disponível apenas para o perfil gestor." />
      </AppShell>
    );
  }

  const atual = resposta?.ano === ano ? resposta : null;
  const dados = atual?.dados;
  const meses = dados?.meses ?? [];
  const mes = meses.find((m) => m.mes === escolhido) ?? meses.at(-1);
  const anos = Array.from({ length: anoAtual - PRIMEIRO_ANO + 1 }, (_, i) => anoAtual - i);

  const totalAnoLiquido = meses.reduce((soma, m) => soma + queVale(m).liquido_centavos, 0);
  const totalAnoPortal = meses.reduce((soma, m) => soma + queVale(m).valor_total_centavos, 0);
  const topo = Math.max(1, ...meses.map((m) => queVale(m).liquido_centavos));
  const valeMes = mes ? queVale(mes) : null;

  const ultima = dados?.ultima_coleta;
  const alertaColeta = ultima && ultima.situacao !== 'ok' ? ultima : null;
  const portalData = mes?.dados_em ?? dados?.dados_em ?? null;

  return (
    <AppShell sectionTitle="Produção" wide>
      <div className="ezze-pagina">
        <Topo>
          <select
            className="select ezze-anos"
            aria-label="Ano"
            value={ano}
            onChange={(e) => { setAno(Number(e.target.value)); setEscolhido(null); }}
          >
            {anos.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
          {meses.length ? (
            <select
              className="select ezze-anos"
              aria-label="Mês"
              value={mes?.mes ?? ''}
              onChange={(e) => setEscolhido(e.target.value)}
            >
              {meses.map((m) => (
                <option key={m.mes} value={m.mes}>{maiuscula(nomeMes(m.mes))}</option>
              ))}
            </select>
          ) : null}
        </Topo>

        {atual?.erro ? (
          <ProducaoErro
            mensagem={atual.erro}
            onRetry={() => { setResposta(null); setTentativa((t) => t + 1); }}
          />
        ) : null}
        {!atual ? <ProducaoSkeleton label="Carregando a produção Ezze…" /> : null}

        {alertaColeta ? (
          <div className="alert alert-warn" role="alert">
            {IconWarning}
            <span>
              {alertaColeta.situacao === 'falha'
                ? `A coleta de ${formatarDataHora(alertaColeta.coletada_em)} falhou: ${motivoFalha(alertaColeta.falha)}.`
                : `A coleta de ${formatarDataHora(alertaColeta.coletada_em)} ficou incompleta: ${alertaColeta.falha ? motivoFalha(alertaColeta.falha) : 'atingiu o teto de consultas ao portal; o restante entra na próxima rodada'}.`}
              {meses.length ? ' Os dados exibidos continuam mantidos.' : ''}
            </span>
          </div>
        ) : null}

        {dados && !mes ? (
          dados.dados_em || dados.cotador_em ? (
            <ProducaoVazio
              titulo={`Nenhum mês em ${ano}`}
              descricao="As coletas guardadas não têm emissões neste ano."
            />
          ) : (
            <ProducaoVazio
              titulo={alertaColeta?.situacao === 'falha' ? 'Nenhum dado disponível' : 'Nenhuma coleta ainda'}
              descricao="Os números da Ezze aparecem depois da primeira coleta do portal ou do Cotador Auto."
            />
          )
        ) : null}

        {dados && mes && valeMes ? (
          <>
            <div className="ezze-meta">
              <div className="ezze-meta-datas">
                <span>
                  <strong>Portal:</strong>{' '}
                  {mes.dados_em
                    ? formatarDataHora(mes.dados_em)
                    : portalData
                      ? `sem coleta neste mês (última em ${formatarDataHora(portalData)})`
                      : 'sem coleta'}
                </span>
                <span>
                  <strong>Cotador:</strong>{' '}
                  {dados.cotador_em ? formatarDataHora(dados.cotador_em) : 'sem carga'}
                </span>
              </div>
              <span className="ezze-meta-nota" role="note">
                {IconWarning}
                <span>Sem total do portal para conferir</span>
              </span>
            </div>

            <section className="ezze-placar" aria-label="Resumo">
              <div className="ezze-placar-mes" key={mes.mes}>
                <SituacaoMes mes={mes} />
                <p className="ezze-rotulo">Líquido em {porExtenso(mes.mes)}</p>
                <Grande texto={reais(valeMes.liquido_centavos)} />
                <dl className="ezze-resumo-stats">
                  <div>
                    <dt>Valor no portal (com IOF)</dt>
                    <dd>{reais(valeMes.valor_total_centavos)}</dd>
                  </div>
                  <div>
                    <dt>Apólices</dt>
                    <dd>{formatarInteiro(valeMes.apolices)}</dd>
                  </div>
                  <div>
                    <dt>Endossos</dt>
                    <dd>{formatarInteiro(valeMes.endossos)}</dd>
                  </div>
                </dl>
                {mes.fechado ? (
                  <div className="ezze-ajuste-box">
                    {temAjuste(mes.ajuste) && mes.ajuste ? (
                      <>
                        <span>
                          <strong>Ajuste pós-fechamento:</strong>{' '}
                          <span className={mes.ajuste.liquido_centavos < 0 ? 'ezze-neg' : 'ezze-pos-valor'}>
                            {comSinal(reais(mes.ajuste.liquido_centavos), mes.ajuste.liquido_centavos)}
                          </span>{' '}
                          (portal {comSinal(reais(mes.ajuste.valor_total_centavos), mes.ajuste.valor_total_centavos)} ·{' '}
                          {comSinal(plural(mes.ajuste.apolices, 'apólice', 'apólices'), mes.ajuste.apolices)} ·{' '}
                          {comSinal(plural(mes.ajuste.endossos, 'endosso', 'endossos'), mes.ajuste.endossos)})
                        </span>
                        <span>
                          <strong>Atual:</strong> {reais(mes.atual.liquido_centavos)} ({reais(mes.atual.valor_total_centavos)} no portal)
                        </span>
                      </>
                    ) : (
                      <span>Números no fechamento, sem ajuste posterior.</span>
                    )}
                  </div>
                ) : null}
              </div>

              <div className="ezze-placar-ano">
                <p className="ezze-rotulo">Líquido acumulado de {dados.ano}</p>
                <p className="ezze-ano-valor">{reais(totalAnoLiquido)}</p>
                <p className="ezze-fraco">
                  em {plural(meses.length, 'mês', 'meses')} · Valor no portal (com IOF): {reais(totalAnoPortal)}
                </p>
                <p className="ezze-fraco">Mês fechado entra com o valor do fechamento; os demais, com o valor atual.</p>
                <p className="ezze-fraco">Não soma com outras seguradoras.</p>
              </div>
            </section>

            <section className="ezze-cartao" aria-labelledby="ezze-evolucao">
              <div className="ezze-cartao-topo">
                <div>
                  <h2 id="ezze-evolucao" className="ezze-titulo">Evolução mês a mês</h2>
                  <p className="ezze-sub">
                    Líquido de cada mês de {dados.ano}. Escolha um mês para ver corretoras e conferências.
                  </p>
                </div>
              </div>
              <div className="ezze-meses" role="group" aria-label="Escolher o mês">
                {meses.map((m) => {
                  const liq = queVale(m).liquido_centavos;
                  return (
                    <button
                      key={m.mes}
                      type="button"
                      aria-pressed={m.mes === mes.mes}
                      aria-label={`${porExtenso(m.mes)}: ${reais(liq)}`}
                      onClick={() => setEscolhido(m.mes)}
                    >
                      <small>{curto(liq)}</small>
                      <span className="ezze-coluna">
                        <span style={{ height: `${Math.max(2, (Math.max(0, liq) / topo) * 100)}%` }} />
                      </span>
                      <b>{nomeMes(m.mes).slice(0, 3)}</b>
                    </button>
                  );
                })}
              </div>
            </section>

            <PorCorretora key={mes.mes} mes={mes} />
            <SemCorretora mes={mes} />
            <LiderAConferir mes={mes} />
            <ForaDoTotal mes={mes} />
            <ConferenciasMes mes={mes} />
          </>
        ) : null}
      </div>
    </AppShell>
  );
}
