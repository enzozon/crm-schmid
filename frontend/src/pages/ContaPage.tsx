import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { apiFetch } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { IconAlert } from '../components/Icons';
import { erroSegundoFator, SegundoFator, type Desafio } from '../auth/SegundoFator';
import { Link, useRouter } from '../router';

export function ContaPage() {
  const { user, refreshSession } = useAuth();
  const { navigate } = useRouter();
  const [desafio, setDesafio] = useState<Desafio | null>(null);
  const [recuperacao, setRecuperacao] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState('');
  const senhaId = useId();
  const codigoId = useId();
  const tituloRef = useRef<HTMLHeadingElement | null>(null);
  const destino = user?.papel === 'corretor' ? '/portal' : '/';

  useEffect(() => {
    if (!desafio) {
      tituloRef.current?.focus();
    }
  }, [desafio]);

  async function iniciar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const dados = new FormData(form);
    setOcupado(true);
    setErro('');
    try {
      const response = await apiFetch('/auth/2fa/troca/iniciar', {
        method: 'POST',
        body: { senha: dados.get('senha'), codigo: dados.get('codigo'), tipo: recuperacao ? 'recuperacao' : 'totp' },
      });
      setDesafio(await response.json());
    } catch (error) {
      setErro(erroSegundoFator(error));
    } finally {
      form.reset();
      setOcupado(false);
    }
  }

  return (
    <main className="auth-page">
      {desafio ? (
        <SegundoFator desafio={desafio} cancelar={() => setDesafio(null)} concluir={async () => {
          setDesafio(null);
          await refreshSession();
        }} />
      ) : (
        <section className="auth-card" aria-labelledby="conta-titulo">
          <div className="auth-card-head">
            <h1 ref={tituloRef} id="conta-titulo" className="auth-card-title" tabIndex={-1}>Minha conta</h1>
            <p className="auth-card-desc">Proteção do seu acesso ao CRM.</p>
          </div>
          {erro && (
            <div className="alert alert-error" role="alert">
              {IconAlert}
              <span>{erro}</span>
            </div>
          )}
          <div className="conta-bloco">
            <h2 className="conta-titulo">Autenticação em dois fatores</h2>
            {user?.mfa_pendente || user?.mfa_dispensado ? (
              <>
                {user.mfa_dispensado
                  ? <p className="conta-texto">2FA opcional nesta fase. Você pode ativá-lo agora.</p>
                  : <p className="conta-texto">2FA pendente{user.mfa_carencia_ate && ` até ${new Date(user.mfa_carencia_ate).toLocaleString('pt-BR')}`}.</p>}
                <a className="btn btn-primary" href="/entrar?configurar-2fa">Configurar 2FA com minha senha</a>
              </>
            ) : (
              <>
                <p className="conta-texto">Autenticação em dois fatores ativa.</p>
                <form className="form-stack" onSubmit={iniciar}>
                  <div className="field">
                    <label className="field-label" htmlFor={senhaId}>Senha atual</label>
                    <input id={senhaId} className="input" name="senha" type="password" autoComplete="current-password" required />
                  </div>
                  <label className="conta-opcao">
                    <input type="checkbox" checked={recuperacao} onChange={(event) => setRecuperacao(event.target.checked)} />
                    Usar código de recuperação
                  </label>
                  <div className="field">
                    <label className="field-label" htmlFor={codigoId}>{recuperacao ? 'Código de recuperação' : 'Código do autenticador'}</label>
                    <input id={codigoId} className="input" name="codigo" autoComplete="one-time-code"
                      inputMode={recuperacao ? 'text' : 'numeric'} pattern={recuperacao ? undefined : '[0-9]{6}'} required />
                  </div>
                  <button className="btn btn-primary" disabled={ocupado}>Trocar autenticador</button>
                </form>
              </>
            )}
          </div>
          <div className="conta-bloco">
            <h2 className="conta-titulo">Senha</h2>
            <Link className="btn btn-secondary" to="/trocar-senha">Trocar senha</Link>
          </div>
          <button className="btn btn-ghost" type="button" onClick={() => navigate(destino)}>Voltar</button>
        </section>
      )}
    </main>
  );
}
