import { useEffect, useState, type FormEvent } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { formatarData } from '../../utils/documentos';
import { reais } from '../metas/api';

type Posicao = components['schemas']['PosicaoMapfre'];
type Coleta = components['schemas']['ColetaMapfre'];

export function MapfreResumo({ posicao }: { posicao: Posicao }) {
  const { oficial, ultima_tentativa: tentativa } = posicao;
  return (
    <section className="surface-card" aria-label="Produção oficial MAPFRE">
      <h2>Última coleta completa</h2>
      {oficial ? (
        <>
          <p>Período de {formatarData(oficial.inicio)} a {formatarData(oficial.fim)}</p>
          <dl>
            <dt>Apólices distintas</dt>
            <dd>{oficial.apolices_distintas}</dd>
            <dt>Prêmio líquido</dt>
            <dd>{reais(oficial.premio_liquido_centavos)}</dd>
          </dl>
        </>
      ) : <p>Nenhuma coleta completa nesta competência.</p>}
      {tentativa?.estado === 'parcial' && (
        <p role="status">
          Última coleta incompleta até {formatarData(tentativa.fim)}.
          {' '}{tentativa.linhas_verificadas} de {tentativa.propostas_portal} propostas conferidas.
          {oficial && ' A posição oficial acima foi preservada.'}
        </p>
      )}
    </section>
  );
}

function ConsultaMapfre({ mes }: { mes: string }) {
  const [posicao, setPosicao] = useState<Posicao | null>(null);
  const [erro, setErro] = useState(false);

  useEffect(() => {
    const controle = new AbortController();
    async function consultar() {
      try {
        const resposta = await apiFetch(`/producao/mapfre?competencia=${mes}-01`, {
          signal: controle.signal,
        });
        const dados = await resposta.json() as Posicao;
        if (!controle.signal.aborted) setPosicao(dados);
      } catch {
        if (!controle.signal.aborted) setErro(true);
      }
    }
    void consultar();
    return () => controle.abort();
  }, [mes]);

  if (erro) return <p role="alert">Não foi possível consultar a produção MAPFRE.</p>;
  return posicao ? <MapfreResumo posicao={posicao} /> : <p role="status">Carregando produção…</p>;
}

function ImportacaoMapfre({ aoImportar }: { aoImportar: (inicio: string) => void }) {
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [mensagem, setMensagem] = useState('');
  const [erro, setErro] = useState('');

  async function importar(evento: FormEvent) {
    evento.preventDefault();
    if (!arquivo || enviando) return;

    setMensagem('');
    setErro('');
    if (arquivo.size > 64 * 1024) {
      setErro('Selecione um pacote agregado de até 64 KiB.');
      return;
    }

    let pacote: unknown;
    try {
      pacote = JSON.parse(await arquivo.text());
    } catch {
      setErro('O arquivo deve ser um JSON válido.');
      return;
    }

    setEnviando(true);
    try {
      const resposta = await apiFetch('/producao/mapfre/coletas', { method: 'POST', body: pacote });
      const salva = await resposta.json() as Coleta;
      aoImportar(salva.inicio);
      setMensagem(salva.estado === 'parcial' ? 'Coleta registrada em conferência.' : 'Coleta completa registrada.');
    } catch (erroApi) {
      setErro(erroApi instanceof ApiError && erroApi.status === 409
        ? 'Este identificador de execução já foi usado com outro conteúdo.'
        : 'Não foi possível importar. Confira o pacote agregado do bot.');
    } finally {
      setEnviando(false);
    }
  }

  return (
    <section className="surface-card">
      <h2>Importar coleta</h2>
      <form onSubmit={(evento) => { void importar(evento); }}>
        <label>
          Pacote agregado MAPFRE (.json)
          <input
            type="file"
            accept=".json,application/json"
            onChange={(evento) => setArquivo(evento.target.files?.[0] ?? null)}
            disabled={enviando}
          />
        </label>
        <button className="btn btn-primary" disabled={!arquivo || enviando}>
          {enviando ? 'Importando…' : 'Importar coleta'}
        </button>
      </form>
      {mensagem && <p role="status">{mensagem}</p>}
      {erro && <p role="alert">{erro}</p>}
    </section>
  );
}

export function MapfrePage() {
  const { user } = useAuth();
  const [mes, setMes] = useState(() => new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit',
  }).format(new Date()));
  const [atualizacao, setAtualizacao] = useState(0);
  const permitido = user?.papel === 'gestor' || user?.papel === 'administrativo';
  useDocumentTitle('Produção MAPFRE');

  return (
    <AppShell sectionTitle="Produção" wide>
      <div className="page-header"><h1>Produção MAPFRE</h1></div>
      <ProducaoSubnav />
      {!permitido ? <p>Consulta disponível para gestores e administrativos.</p> : (
        <>
          <section className="surface-card">
            <label>Competência <input type="month" value={mes} onChange={(e) => setMes(e.target.value)} /></label>
          </section>
          {mes && <ConsultaMapfre key={`${mes}:${atualizacao}`} mes={mes} />}
          {user?.papel === 'gestor' && (
            <ImportacaoMapfre aoImportar={(inicio) => {
              setMes(inicio.slice(0, 7));
              setAtualizacao((valor) => valor + 1);
            }} />
          )}
        </>
      )}
    </AppShell>
  );
}
