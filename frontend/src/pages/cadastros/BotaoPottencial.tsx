import { useState } from 'react';
import { ApiError } from '../../api/client';
import { lerFichaPottencial } from './api';

/** Spec 065: a extensão é a pasta `extensao` do repositório bot-pottencial-cadastro. */
const EXTENSAO = 'ldolblhdnmeiifiooepdakhaejpolebg';
const FORMATO = 'pottencial-ficha-1';

interface ChromeRuntime {
  lastError?: unknown;
  sendMessage(id: string, mensagem: unknown, responder: (resposta: unknown) => void): void;
}

/** null: extensão ausente, desligada ou navegador sem suporte. */
function falarComExtensao(mensagem: unknown): Promise<{ formato?: string; ok?: boolean } | null> {
  const runtime = (globalThis as { chrome?: { runtime?: ChromeRuntime } }).chrome?.runtime;
  if (!runtime?.sendMessage) return Promise.resolve(null);
  return new Promise((resolve) => {
    try {
      runtime.sendMessage(EXTENSAO, mensagem, (resposta) => {
        resolve(runtime.lastError ? null : ((resposta as { formato?: string; ok?: boolean }) ?? null));
      });
    } catch {
      resolve(null);
    }
  });
}

const SEM_EXTENSAO =
  'A extensão da Schmid não está neste navegador. Use o Chrome e peça a instalação ao responsável pelo CRM.';
const RECUSAS: Record<string, string> = {
  sem_aceite: 'A corretora ainda não deu o aceite para a Pottencial.',
  sem_responsavel: 'Falta o sócio responsável no pedido. Peça para completar o cadastro.',
  cadastro_encerrado: 'Este cadastro já foi enviado ou encerrado.',
  divergencia_bloqueia: 'Há divergência nos dados da corretora. Confira o CNPJ e a situação na Receita.',
};
const CAMPOS: Record<string, string> = {
  razao_social: 'razão social',
  cnpj: 'CNPJ',
  email: 'e-mail da corretora',
  responsavel_nome: 'nome do sócio responsável',
  responsavel_cpf: 'CPF do sócio responsável',
  responsavel_celular: 'celular do sócio responsável',
};

function motivo(erro: unknown): string {
  if (erro instanceof ApiError) {
    const recusa = erro.status === 409 && erro.detail ? RECUSAS[erro.detail] : undefined;
    if (recusa) return recusa;
    if (erro.status === 422 && erro.campo) {
      return `A Pottencial não aceita o valor deste campo: ${CAMPOS[erro.campo] ?? erro.campo}. Corrija no pedido.`;
    }
  }
  return 'Não foi possível abrir a Pottencial. Tente de novo.';
}

export function BotaoPottencial({ parId, onUnauthorized }: { parId: string; onUnauthorized: () => void }) {
  const [abrindo, setAbrindo] = useState(false);
  const [aviso, setAviso] = useState<{ texto: string; erro: boolean } | null>(null);

  async function abrir() {
    setAbrindo(true);
    setAviso(null);
    try {
      // Antes de ler os dados: sem a extensão, nada é lido nem registrado.
      if ((await falarComExtensao({ tipo: 'formato' }))?.formato !== FORMATO) {
        setAviso({ texto: SEM_EXTENSAO, erro: true });
        return;
      }
      const ficha = await lerFichaPottencial(parId);
      const aberta = (await falarComExtensao({ tipo: 'preencher', ficha }))?.ok === true;
      setAviso(
        aberta
          ? { texto: 'Pottencial aberta em outra aba. Confira cada passo antes de avançar.', erro: false }
          : { texto: motivo(null), erro: true },
      );
    } catch (erro) {
      if (erro instanceof ApiError && erro.status === 401) onUnauthorized();
      else setAviso({ texto: motivo(erro), erro: true });
    } finally {
      setAbrindo(false);
    }
  }

  return (
    <div className="cad-robo">
      <button
        type="button"
        className="btn btn-primary btn-sm"
        onClick={() => void abrir()}
        disabled={abrindo}
        aria-busy={abrindo}
      >
        {abrindo ? 'Abrindo…' : 'Cadastrar na Pottencial'}
      </button>
      {aviso ? (
        <p className="cad-sub" role={aviso.erro ? 'alert' : 'status'}>
          {aviso.texto}
        </p>
      ) : null}
    </div>
  );
}
