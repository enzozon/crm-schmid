import { useEffect, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import { AppShell } from '../../components/AppShell';
import { FechamentoSeguradora } from '../../components/producao/FechamentoSeguradora';
import type { SeguradoraFechamento } from '../../components/producao/fechamentoTextos';
import { ProducaoErro, ProducaoSkeleton, ProducaoVazio } from '../../components/producao/ProducaoStates';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link } from '../../router';

type Fechamento = components['schemas']['FechamentoMensal'];

const MESES_NA_LISTA = 12;
const textoErro = (e: unknown) =>
  e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível concluir a operação.';

function nomeDoMes(iso: string): string {
  const [ano, mes] = iso.split('-').map(Number);
  return new Date(ano!, mes! - 1, 1).toLocaleDateString('pt-BR', { month: 'long', year: 'numeric' });
}

/** Os meses já encerrados, do mais novo ao mais antigo, e sempre o que está na tela. */
function opcoes(atual: string): string[] {
  const hoje = new Date();
  const meses = Array.from({ length: MESES_NA_LISTA }, (_, i) => {
    const d = new Date(hoje.getFullYear(), hoje.getMonth() - 1 - i, 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`;
  });
  return [...new Set([atual, ...meses])].sort().reverse();
}

const ler = (mes: string | null, signal?: AbortSignal) =>
  apiFetch(`/producao/fechamento${mes ? `?mes=${mes}` : ''}`, { signal })
    .then((r) => r.json() as Promise<Fechamento>);

export function FechamentoPage() {
  useDocumentTitle('Fechamento mensal');
  const [mes, setMes] = useState<string | null>(null); // null: o servidor escolhe o mês anterior
  const [tentativa, setTentativa] = useState(0);
  const [dados, setDados] = useState<Fechamento | null>(null);
  const [erro, setErro] = useState('');
  const [marcando, setMarcando] = useState<string | null>(null);
  const [erroMarca, setErroMarca] = useState<{ seguradora: string; texto: string } | null>(null);

  useEffect(() => {
    const c = new AbortController();
    ler(mes, c.signal)
      .then((r) => { if (!c.signal.aborted) { setDados(r); setErro(''); } })
      .catch((e: unknown) => { if (!c.signal.aborted) { setDados(null); setErro(textoErro(e)); } });
    return () => c.abort();
  }, [mes, tentativa]);

  const trocarMes = (novo: string) => {
    setDados(null);
    setErroMarca(null);
    setMes(novo);
  };

  const marcar = async (s: SeguradoraFechamento, doMes: string) => {
    setMarcando(s.seguradora);
    setErroMarca(null);
    try {
      const r = await apiFetch('/producao/fechamento/marcas', {
        method: 'POST',
        body: { seguradora: s.seguradora, mes: doMes, versao: s.versao },
      });
      const nova = await r.json() as SeguradoraFechamento;
      setDados((d) => d && d.mes === doMes
        ? { ...d, seguradoras: d.seguradoras.map((x) => (x.seguradora === nova.seguradora ? nova : x)) }
        : d);
    } catch (falha) {
      setErroMarca({ seguradora: s.seguradora, texto: textoErro(falha) });
      // Recusa por número novo: a tela precisa mostrar o que o servidor viu.
      if (falha instanceof ApiError && falha.status === 409) setTentativa((n) => n + 1);
    } finally {
      setMarcando(null);
    }
  };

  const mostrado = dados?.mes ?? mes;
  return (
    <AppShell sectionTitle="Produção">
      <div className="page-header">
        <div>
          <h1 className="page-title">Fechamento mensal</h1>
          <p className="page-desc">
            Portal, CRM e Metas lado a lado. Marcar conferido é só um registro: não muda o que vai para as Metas.
          </p>
        </div>
        <Link to="/producao" className="btn btn-secondary btn-sm">← Produção</Link>
      </div>
      {mostrado ? (
        <div className="filter-toolbar">
          <label htmlFor="fechamento-mes">Mês</label>
          <select id="fechamento-mes" className="select prod-select" value={mostrado} disabled={marcando !== null}
            onChange={(e) => trocarMes(e.target.value)}>
            {opcoes(mostrado).map((m) => <option key={m} value={m}>{nomeDoMes(m)}</option>)}
          </select>
        </div>
      ) : null}
      {erro ? <ProducaoErro mensagem={erro} onRetry={() => { setErro(''); setTentativa((n) => n + 1); }} /> : null}
      {!dados && !erro ? <ProducaoSkeleton label="Carregando o fechamento…" /> : null}
      {dados && dados.seguradoras.length === 0 ? (
        <ProducaoVazio titulo="Nenhum fechamento para o seu perfil"
          descricao="O fechamento aparece para o gestor, para quem edita as Metas e para o titular da Justos." />
      ) : null}
      {dados?.seguradoras.map((s) => (
        <FechamentoSeguradora key={s.seguradora} dados={s} mes={nomeDoMes(dados.mes)} podeMarcar={dados.pode_marcar}
          ocupado={marcando === s.seguradora}
          erro={erroMarca?.seguradora === s.seguradora ? erroMarca.texto : undefined}
          onMarcar={() => void marcar(s, dados.mes)} />
      ))}
    </AppShell>
  );
}
