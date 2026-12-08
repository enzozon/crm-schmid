import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../../api/client';
import { formatarDataHora } from '../../utils/documentos';
import {
  dispararRobo,
  lerPrevia,
  type CampoPrevia,
  type ExecucaoRobo,
  type RecusaRobo,
  type StatusPar,
} from './api';

// Spec 017i (F4a): o robô preenche o site da Excelsior e para antes de "Finalizar".
// O "Confirmar envio" (gestor) é da F4b; aqui só disparar e ver a prévia.
const SITUACAO: Record<ExecucaoRobo['situacao'], { label: string; cls: string }> = {
  pendente: { label: 'Na fila', cls: 'badge badge-warn' },
  rodando: { label: 'Preenchendo', cls: 'badge badge-warn' },
  previa_pronta: { label: 'Prévia pronta', cls: 'badge badge-success' },
  ja_cadastrado: { label: 'Já cadastrado — conferir', cls: 'badge badge-warn' },
  revisao_manual: { label: 'Revisão manual', cls: 'badge badge-warn' },
  bloqueado: { label: 'Bloqueado', cls: 'badge badge-error' },
  erro: { label: 'Falhou', cls: 'badge badge-error' },
};

const MOTIVO: Record<string, string> = {
  ja_cadastrado: 'a Excelsior diz que o CNPJ já tem cadastro; nada foi preenchido',
  modo_atualizar: 'o site abriu em "Atualize seus dados"',
  modo_incerto: 'não deu para confirmar que é um cadastro novo',
  assessoria_nome_vazio: 'o nome da assessoria não apareceu no site',
  sem_aceite: 'o pedido não tem aceite com a Ciência da Excelsior',
  status_invalido: 'o par saiu de "Pronto para envio"',
  config_incompleta: 'configuração da Excelsior incompleta',
  tela: 'a tela do site não era a esperada',
  tentativas: 'o robô parou três vezes no meio',
};

const RECUSA: Record<RecusaRobo, string> = {
  robo_indisponivel: 'Não há robô para esta seguradora.',
  status_invalido: 'O par precisa estar em "Pronto para envio".',
  sem_aceite: 'Bloqueado: o pedido não tem aceite com a Ciência da Excelsior.',
  ja_na_fila: 'O robô já está com este par na fila.',
};

function valorTexto({ valor: v }: CampoPrevia) {
  if (typeof v === 'boolean') return v ? 'Sim' : 'Não';
  if (Array.isArray(v)) return v.length > 0 ? v.join(', ') : '—';
  return v === '' ? '—' : v;
}

export function RoboExcelsior({
  parId,
  status,
  onUnauthorized,
}: {
  parId: string;
  status: StatusPar;
  onUnauthorized: () => void;
}) {
  const [execucao, setExecucao] = useState<ExecucaoRobo | null | undefined>(undefined);
  const [erro, setErro] = useState<string | null>(null);
  const [disparando, setDisparando] = useState(false);

  const carregar = useCallback(
    (signal?: AbortSignal) =>
      lerPrevia(parId, signal)
        .then(setExecucao)
        .catch((error: unknown) => {
          if (error instanceof DOMException && error.name === 'AbortError') return;
          if (error instanceof ApiError && error.status === 401) {
            onUnauthorized();
            return;
          }
          setErro('Não foi possível carregar a prévia do robô.');
        }),
    [parId, onUnauthorized],
  );

  useEffect(() => {
    const controller = new AbortController();
    void carregar(controller.signal);
    return () => controller.abort();
  }, [carregar]);

  async function disparar() {
    setDisparando(true);
    setErro(null);
    try {
      await dispararRobo(parId);
      await carregar();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      const codigo = error instanceof ApiError ? (error.detail as RecusaRobo | undefined) : undefined;
      setErro(codigo && codigo in RECUSA ? RECUSA[codigo] : 'Não foi possível disparar o robô.');
    } finally {
      setDisparando(false);
    }
  }

  const ativo = execucao?.situacao === 'pendente' || execucao?.situacao === 'rodando';
  return (
    <div className="cad-robo" aria-label="Robô Excelsior">
      <p>
        <strong>Robô Excelsior</strong>{' '}
        {execucao ? (
          <span className={SITUACAO[execucao.situacao].cls}>{SITUACAO[execucao.situacao].label}</span>
        ) : null}
        {execucao?.motivo ? (
          <span className="cad-sub"> · {MOTIVO[execucao.motivo] ?? execucao.motivo}</span>
        ) : null}
      </p>
      {erro ? (
        <div className="alert alert-error" role="alert">
          {erro}
        </div>
      ) : null}
      {execucao === undefined && !erro ? (
        <p className="cad-sub" role="status">
          Carregando prévia…
        </p>
      ) : null}
      {status === 'pronto_para_envio' && !ativo ? (
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={disparando}
          onClick={() => void disparar()}
        >
          {disparando ? 'Disparando…' : 'Disparar (preparar)'}
        </button>
      ) : null}
      {execucao?.situacao === 'previa_pronta' && execucao.previa ? (
        <>
          {execucao.invalidada ? (
            <div className="alert alert-error" role="alert">
              Os dados mudaram depois da prévia: ela não vale mais. Dispare de novo.
            </div>
          ) : execucao.expirada ? (
            <div className="alert alert-error" role="alert">
              A prévia expirou (24 h). Dispare de novo.
            </div>
          ) : (
            <p className="cad-sub">
              Válida até {execucao.expira_em ? formatarDataHora(execucao.expira_em) : '—'} ·
              parou antes de &quot;Finalizar&quot;
            </p>
          )}
          <div className="table-scroll">
            <table className="data-table">
              <caption className="sr-only">Prévia do envio à Excelsior</caption>
              <thead>
                <tr>
                  <th scope="col">Etapa</th>
                  <th scope="col">Campo</th>
                  <th scope="col">Como será enviado</th>
                </tr>
              </thead>
              <tbody>
                {execucao.previa.map((c) => (
                  <tr key={`${c.etapa}-${c.campo}`}>
                    <td>{c.etapa}</td>
                    <th scope="row">{c.campo}</th>
                    <td className="mono">{valorTexto(c)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="cad-sub mono" title="Hash da prévia">
            {execucao.previa_sha256?.slice(0, 16)}
          </p>
        </>
      ) : null}
    </div>
  );
}
