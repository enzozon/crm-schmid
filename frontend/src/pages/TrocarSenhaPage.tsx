import { useEffect, useId, useRef, useState, type FormEvent, type RefObject } from 'react';
import { ApiError, trocarSenha } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { IconAlert, IconCheck, IconEye, IconEyeOff } from '../components/Icons';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link } from '../router';

const MIN = 12;
const MAX = 256;
const DICA = `Mínimo de ${MIN} caracteres (máximo de ${MAX}).`;

type Campo = 'atual' | 'nova' | 'confirmacao';

function CampoSenha({ rotulo, valor, mudar, erro, dica, autoComplete, inputRef, desabilitado }: {
  rotulo: string;
  valor: string;
  mudar: (valor: string) => void;
  erro?: string;
  dica?: string;
  autoComplete: 'current-password' | 'new-password';
  inputRef: RefObject<HTMLInputElement | null>;
  desabilitado: boolean;
}) {
  const id = useId();
  const [visivel, setVisivel] = useState(false);
  const descricao = [dica && `${id}-dica`, erro && `${id}-erro`].filter(Boolean).join(' ');
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">{rotulo}</label>
      <div className="password-wrap">
        <input
          ref={inputRef}
          id={id}
          type={visivel ? 'text' : 'password'}
          className="input"
          autoComplete={autoComplete}
          value={valor}
          onChange={(event) => mudar(event.target.value)}
          aria-invalid={erro ? 'true' : undefined}
          aria-describedby={descricao || undefined}
          readOnly={desabilitado}
          required
        />
        <button
          type="button"
          className="password-toggle"
          aria-label={`${visivel ? 'Ocultar' : 'Mostrar'}: ${rotulo.toLowerCase()}`}
          aria-pressed={visivel}
          onClick={() => setVisivel((antes) => !antes)}
        >
          {visivel ? IconEyeOff : IconEye}
        </button>
      </div>
      {dica ? <p id={`${id}-dica`} className="field-hint">{dica}</p> : null}
      {erro ? (
        <p id={`${id}-erro`} className="field-error">
          {IconAlert}
          <span>{erro}</span>
        </p>
      ) : null}
    </div>
  );
}

export function TrocarSenhaPage() {
  useDocumentTitle('Trocar senha');
  const { user, clearSession } = useAuth();
  const [atual, setAtual] = useState('');
  const [nova, setNova] = useState('');
  const [confirmacao, setConfirmacao] = useState('');
  const [erros, setErros] = useState<Partial<Record<Campo, string>>>({});
  const [erroGeral, setErroGeral] = useState('');
  const [trocada, setTrocada] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const tituloRef = useRef<HTMLHeadingElement | null>(null);
  const atualRef = useRef<HTMLInputElement | null>(null);
  const novaRef = useRef<HTMLInputElement | null>(null);
  const confirmacaoRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    tituloRef.current?.focus();
  }, []);

  function recusar(campo: Campo, mensagem: string) {
    setErros({ [campo]: mensagem });
    ({ atual: atualRef, nova: novaRef, confirmacao: confirmacaoRef })[campo].current?.focus();
  }

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (enviando) return;
    setErros({});
    setErroGeral('');
    setTrocada(false);
    if (!atual) return recusar('atual', 'Informe a senha atual.');
    // Toda senha gravada tem de MIN a MAX caracteres: fora disso a atual já está errada.
    if (atual.length < MIN || atual.length > MAX) return recusar('atual', 'Senha atual incorreta.');
    if (nova.length < MIN) return recusar('nova', `A senha deve ter pelo menos ${MIN} caracteres.`);
    if (nova.length > MAX) return recusar('nova', `A senha deve ter no máximo ${MAX} caracteres.`);
    if (nova === atual) return recusar('nova', 'A senha nova precisa ser diferente da atual.');
    if (confirmacao !== nova) return recusar('confirmacao', 'As senhas não conferem.');

    setEnviando(true);
    try {
      await trocarSenha({ senha_atual: atual, senha_nova: nova });
      setAtual('');
      setNova('');
      setConfirmacao('');
      setTrocada(true);
    } catch (error) {
      const status = error instanceof ApiError ? error.status : 0;
      if (error instanceof ApiError && status === 401) {
        if (error.detail === 'Não autenticado') clearSession();
        else recusar('atual', 'Senha atual incorreta.');
      } else if (error instanceof ApiError && status === 429) {
        const minutos = Math.ceil((error.retryAfter ?? 900) / 60);
        setErroGeral(`Muitas tentativas. Tente de novo em ${minutos} min.`);
      } else if (status === 409) {
        setErroGeral('Seu acesso mudou durante a troca. Tente de novo.');
      } else {
        setErroGeral('Não foi possível trocar a senha agora. Tente de novo.');
      }
    } finally {
      setEnviando(false);
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-container">
        <section className="auth-card form-stack">
          <h1 ref={tituloRef} tabIndex={-1} className="auth-card-title">Trocar senha</h1>
          {trocada ? (
            <div className="alert alert-success" role="status">
              {IconCheck}
              <span>Senha trocada. Os outros acessos abertos foram encerrados.</span>
            </div>
          ) : null}
          {erroGeral ? (
            <div className="alert alert-error" role="alert">
              {IconAlert}
              <span>{erroGeral}</span>
            </div>
          ) : null}
          <form className="form-stack" onSubmit={enviar} noValidate>
            <CampoSenha rotulo="Senha atual" valor={atual} mudar={setAtual} erro={erros.atual}
              autoComplete="current-password" inputRef={atualRef} desabilitado={enviando} />
            <CampoSenha rotulo="Nova senha" valor={nova} mudar={setNova} erro={erros.nova} dica={DICA}
              autoComplete="new-password" inputRef={novaRef} desabilitado={enviando} />
            <CampoSenha rotulo="Confirmar nova senha" valor={confirmacao} mudar={setConfirmacao}
              erro={erros.confirmacao} autoComplete="new-password" inputRef={confirmacaoRef}
              desabilitado={enviando} />
            <button type="submit" className="btn btn-primary btn-full" disabled={enviando} aria-busy={enviando}>
              {enviando ? 'Trocando…' : 'Trocar senha'}
            </button>
          </form>
          <Link className="btn btn-secondary btn-full" to={user?.papel === 'corretor' ? '/portal' : '/'}>
            Voltar
          </Link>
        </section>
      </div>
    </main>
  );
}
