import { useEffect, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { ProducaoAcessoRestrito, ProducaoErro, ProducaoSkeleton, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { RankingSuhai, SemCorretoraSuhai } from '../../components/producao/suhai/Tabelas';
import { comSinal, motivoFalha, queVale } from '../../components/producao/suhai/textos';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { formatarDataHora } from '../../utils/documentos';
import { formatarCompetencia, formatarInteiro, podeVerSuhai } from '../../utils/producaoFormat';
import { reais } from '../metas/api';

type Producao = components['schemas']['ProducaoSuhai'];
type Mes = components['schemas']['MesSuhai'];

// shortcut: a primeira coleta é de 2026 (spec 061); não há carga anterior.
const PRIMEIRO_ANO = 2026;

function Situacao({ mes }: { mes: Mes }) {
  if (mes.aberto) {
    // competência em base 1 e Date em base 0: isto já é o primeiro dia do mês seguinte
    const terminou = new Date() >= new Date(Number(mes.mes.slice(0, 4)), Number(mes.mes.slice(5, 7)), 1);
    return (
      <span className="badge badge-info">
        {terminou ? 'Mês encerrado, ainda aberto: fecha no 5º dia útil' : 'Mês em andamento'}
      </span>
    );
  }
  if (!mes.fechado_em) {
    return <span className="badge badge-warn">Sem coleta depois do fim do mês: número parcial</span>;
  }
  const quando = formatarDataHora(mes.fechado_em);
  return mes.fechado_depois_do_prazo
    ? <span className="badge badge-warn">Fechado depois do prazo, em {quando}</span>
    : <span className="badge badge-success">Fechado em {quando}</span>;
}

function Total({ mes, documento, titulo, um, varios }: {
  mes: Mes; documento: 'apolice' | 'endosso'; titulo: string; um: string; varios: string;
}) {
  const linha = mes.totais.find((t) => t.documento === documento);
  if (!linha) return null;
  const quantos = (q: number) => `${formatarInteiro(q)} ${Math.abs(q) === 1 ? um : varios}`;
  const { ajuste } = linha;
  const vale = queVale(linha);
  return (
    <article className="kpi-card suhai-total" aria-label={titulo}>
      <h3>{titulo}</h3>
      <p className="suhai-total-valor">{reais(vale.valor_centavos)}</p>
      <p className="kpi-sub">{quantos(vale.quantidade)}{ajuste ? ' no fechamento' : ''}</p>
      {ajuste ? (
        <dl className="suhai-fechamento">
          <div>
            <dt>Ajuste depois do fechamento</dt>
            <dd>
              {comSinal(reais(ajuste.valor_centavos), ajuste.valor_centavos)}
              <small>{comSinal(quantos(ajuste.quantidade), ajuste.quantidade)}</small>
            </dd>
          </div>
          <div>
            <dt>Atual</dt>
            <dd>{reais(linha.atual.valor_centavos)}<small>{quantos(linha.atual.quantidade)}</small></dd>
          </div>
        </dl>
      ) : null}
    </article>
  );
}

export function SuhaiPage() {
  useDocumentTitle('Produção · Suhai');
  const { user } = useAuth();
  const gestor = podeVerSuhai(user?.papel);
  const anoAtual = Math.max(new Date().getFullYear(), PRIMEIRO_ANO);
  const [ano, setAno] = useState(anoAtual);
  const [escolhido, setEscolhido] = useState<string | null>(null);
  const [resposta, setResposta] = useState<{ ano: number; dados?: Producao; erro?: string } | null>(null);
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    if (!gestor) return;
    const c = new AbortController();
    apiFetch(`/producao/suhai?ano=${ano}`, { signal: c.signal })
      .then((r) => r.json() as Promise<Producao>)
      .then((dados) => { if (!c.signal.aborted) setResposta({ ano, dados }); })
      .catch((e: unknown) => {
        if (c.signal.aborted) return;
        const erro = e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível carregar a produção da Suhai.';
        setResposta({ ano, erro });
      });
    return () => c.abort();
  }, [gestor, ano, tentativa]);

  if (user && !gestor) {
    return (
      <AppShell sectionTitle="Produção">
        <ProducaoSubnav />
        <ProducaoAcessoRestrito mensagem="Esta área está disponível apenas para o perfil gestor." />
      </AppShell>
    );
  }

  const atual = resposta?.ano === ano ? resposta : null;
  const dados = atual?.dados;
  const mes = dados?.meses.find((m) => m.mes === escolhido) ?? dados?.meses.at(-1);
  const falha = dados?.ultima_coleta?.situacao === 'falha' ? dados.ultima_coleta : null;

  return (
    <AppShell sectionTitle="Produção" wide>
      <div className="page-header">
        <h1>Produção Suhai</h1>
        <p>Apólices e endossos do mês, por corretora.</p>
      </div>
      <ProducaoSubnav />

      <div className="suhai-barra">
        <label className="suhai-ano">Ano
          <select className="input" value={ano}
            onChange={(e) => { setAno(Number(e.target.value)); setEscolhido(null); }}>
            {Array.from({ length: anoAtual - PRIMEIRO_ANO + 1 }, (_, i) => anoAtual - i)
              .map((a) => <option key={a}>{a}</option>)}
          </select>
        </label>
        {mes ? (
          <>
            <div className="seg-control suhai-meses" role="group" aria-label="Mês">
              {dados?.meses.map((m) => (
                <button key={m.mes} type="button" className="seg-btn" aria-pressed={m.mes === mes.mes}
                  onClick={() => setEscolhido(m.mes)}>
                  {formatarCompetencia(m.mes)}
                </button>
              ))}
            </div>
            <div className="suhai-situacao">
              <Situacao mes={mes} />
              <span>Dados de {formatarDataHora(mes.dados_em)}</span>
            </div>
          </>
        ) : null}
      </div>

      {atual?.erro ? (
        <ProducaoErro mensagem={atual.erro}
          onRetry={() => { setResposta(null); setTentativa((t) => t + 1); }} />
      ) : null}
      {!atual ? <ProducaoSkeleton label="Carregando a produção Suhai…" /> : null}
      {falha ? (
        <div className="alert alert-warn suhai-falha" role="alert">
          <span>
            A coleta de {formatarDataHora(falha.coletada_em)} falhou: {motivoFalha(falha.falha)}.
            {dados?.dados_em ? ' Os números abaixo são os da última coleta que deu certo.' : ''}
          </span>
        </div>
      ) : null}
      {dados && !mes ? (
        dados.dados_em
          ? <ProducaoVazio titulo={`Nenhum mês em ${ano}`} descricao="As coletas guardadas não cobrem este ano." />
          : <ProducaoVazio titulo="Nenhuma coleta ainda"
              descricao="Os números aparecem depois da primeira coleta que der certo." />
      ) : null}

      {mes ? (
        <>
          <section className="suhai-topo" aria-labelledby="suhai-topo-titulo">
            <h2 id="suhai-topo-titulo">Produção no painel da Suhai</h2>
            <div className="suhai-totais">
              <Total mes={mes} documento="apolice" titulo="Apólices" um="apólice" varios="apólices" />
              <Total mes={mes} documento="endosso" titulo="Endossos" um="endosso" varios="endossos" />
            </div>
          </section>
          <RankingSuhai key={mes.mes} linhas={mes.corretoras} />
          <SemCorretoraSuhai linhas={mes.sem_corretora} />
        </>
      ) : null}
    </AppShell>
  );
}
