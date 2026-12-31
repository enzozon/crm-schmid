import { useEffect, useRef, useState, type FormEvent } from 'react';
import { QRCodeSVG } from 'qrcode.react';
import { ApiError, apiFetch } from '../api/client';

export interface Desafio {
  // concluido: 2FA dispensado pela política do inquilino; a sessão já foi emitida (spec 015)
  etapa: 'verificar' | 'cadastrar' | 'trocar' | 'concluido';
  expira_em: string;
  carencia_ate?: string | null;
}

export function erroSegundoFator(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return `Muitas tentativas. Aguarde ${error.retryAfter ?? 900} segundos.`;
    if (error.status === 401) return 'Dados inválidos ou etapa expirada. Se necessário, reinicie.';
    if (error.status === 409) return 'Esta etapa deixou de estar disponível. Reinicie.';
  }
  return 'Não foi possível concluir a operação. Tente novamente.';
}

interface Cadastro {
  uri_otpauth: string;
  chave_manual: string;
}

export function SegundoFator({ desafio, concluir, cancelar }: {
  desafio: Desafio;
  concluir: () => Promise<void>;
  cancelar: () => void;
}) {
  const [cadastro, setCadastro] = useState<Cadastro | null>(null);
  const [codigos, setCodigos] = useState<string[] | null>(null);
  const [codigo, setCodigo] = useState('');
  const [recuperacao, setRecuperacao] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState('');
  const verificar = desafio.etapa === 'verificar';
  const carencia = desafio.carencia_ate;
  const [podeAdiar, setPodeAdiar] = useState(() => !!carencia && Date.parse(carencia) > Date.now());
  const tituloRef = useRef<HTMLHeadingElement | null>(null);
  const etapaAtual = codigos ? 'codigos' : cadastro ? 'qr' : desafio.etapa;

  useEffect(() => {
    tituloRef.current?.focus();
  }, [etapaAtual]);

  useEffect(() => {
    if (!carencia) return;
    const timer = window.setTimeout(() => setPodeAdiar(false), Date.parse(carencia) - Date.now());
    return () => window.clearTimeout(timer);
  }, [carencia]);

  async function executar(acao: () => Promise<void>) {
    setOcupado(true);
    setErro('');
    try {
      await acao();
    } catch (error) {
      setErro(erroSegundoFator(error));
    } finally {
      setOcupado(false);
    }
  }

  function confirmar(event: FormEvent) {
    event.preventDefault();
    void executar(async () => {
      const prova = codigo;
      setCodigo('');
      if (verificar) {
        await apiFetch('/auth/2fa/verificar', {
          method: 'POST', body: { tipo: recuperacao ? 'recuperacao' : 'totp', codigo: prova },
        });
        await concluir();
      } else {
        const resposta = await apiFetch('/auth/2fa/cadastro/confirmar', {
          method: 'POST', body: { codigo: prova },
        });
        const dados: { codigos_recuperacao: string[] } = await resposta.json();
        setCadastro(null);
        setCodigos(dados.codigos_recuperacao);
      }
    });
  }

  function salvarCodigos() {
    if (!codigos) return;
    const url = URL.createObjectURL(new Blob([codigos.join('\n')], { type: 'text/plain' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'crm-codigos-de-recuperacao.txt';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <section className="auth-card form-stack" aria-label="Autenticação em dois fatores">
      <h1 ref={tituloRef} tabIndex={-1}>
        {codigos ? 'Códigos de recuperação' : verificar ? 'Verifique sua identidade' : 'Configure seu autenticador'}
      </h1>
      {erro && <p role="alert">{erro}</p>}
      {codigos ? (
        <>
          <p>Guarde estes códigos em local seguro. Cada código pode ser usado uma vez.</p>
          <ul role="list">{codigos.map((item) => <li key={item}><code>{item}</code></li>)}</ul>
          <button className="btn" type="button" onClick={salvarCodigos}>Salvar códigos</button>
          <button className="btn btn-primary" type="button" disabled={ocupado}
            onClick={() => void executar(concluir)}>Continuar</button>
        </>
      ) : (
        <>
          <p>Etapa válida até {new Date(desafio.expira_em).toLocaleTimeString('pt-BR')}.</p>
          {cadastro && (
            <>
              <QRCodeSVG value={cadastro.uri_otpauth} title="QR do autenticador" />
              <p>Chave manual <code>{cadastro.chave_manual}</code></p>
            </>
          )}
          {verificar || cadastro ? (
            <form className="form-stack" onSubmit={confirmar}>
              <label className="field">
                {recuperacao ? 'Código de recuperação' : 'Código do autenticador'}
                <input className="input" value={codigo} onChange={(event) => setCodigo(event.target.value)}
                  autoComplete="one-time-code" inputMode={recuperacao ? 'text' : 'numeric'}
                  pattern={recuperacao ? undefined : '[0-9]{6}'} maxLength={recuperacao ? 64 : 6}
                  disabled={ocupado} required />
              </label>
              <button className="btn btn-primary" disabled={ocupado}>Confirmar</button>
              {verificar && <button className="btn" type="button" disabled={ocupado} onClick={() => {
                setCodigo('');
                setRecuperacao(!recuperacao);
              }}>{recuperacao ? 'Usar autenticador' : 'Usar código de recuperação'}</button>}
            </form>
          ) : (
            <button className="btn btn-primary" type="button" disabled={ocupado}
              onClick={() => void executar(async () => {
                const resposta = await apiFetch('/auth/2fa/cadastro/iniciar', { method: 'POST' });
                setCadastro(await resposta.json());
              })}>Mostrar QR e chave manual</button>
          )}
          {podeAdiar && carencia && (
            <>
              <p>Configure até {new Date(carencia).toLocaleString('pt-BR')}.</p>
              <button className="btn" type="button" disabled={ocupado} onClick={() => void executar(async () => {
                await apiFetch('/auth/2fa/adiar', { method: 'POST' });
                await concluir();
              })}>Configurar depois</button>
            </>
          )}
          <button className="btn" type="button" disabled={ocupado} onClick={() => void executar(async () => {
            await apiFetch('/auth/2fa/cancelar', { method: 'POST' });
            cancelar();
          })}>Cancelar</button>
        </>
      )}
    </section>
  );
}
