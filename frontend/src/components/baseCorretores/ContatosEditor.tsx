import { IconAlert, IconPlus } from '../Icons';

export interface ContatoFormItem {
  localKey: string;
  id: string | null;
  nome: string;
  cargo: string;
  telefone: string;
  email: string;
  principal: boolean;
}

interface ContatosEditorProps {
  contatos: ContatoFormItem[];
  errors: Record<string, string>;
  disabled: boolean;
  onAdd: () => void;
  onChange: <K extends keyof Omit<ContatoFormItem, 'localKey' | 'id'>>(
    localKey: string,
    field: K,
    value: ContatoFormItem[K],
  ) => void;
}

export function ContatosEditor({
  contatos,
  errors,
  disabled,
  onAdd,
  onChange,
}: ContatosEditorProps) {
  const temContatoSalvo = contatos.some((ct) => ct.id !== null);

  return (
    <div className="cadastro-contatos-wrap">
      <div className="cadastro-contatos-head">
        <div>
          <h3 className="cadastro-sub-title">Contatos da corretora</h3>
          <p className="field-hint">
            {temContatoSalvo
              ? 'Adicione novos contatos ou atualize os existentes (contatos salvos não são excluídos).'
              : 'Informe pelo menos nome, telefone ou e-mail para cada contato preenchido.'}
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={disabled}
          onClick={onAdd}
        >
          {IconPlus}
          <span>Adicionar contato</span>
        </button>
      </div>

      {contatos.length === 0 ? (
        <div className="ficha-empty-box">
          Nenhum contato informado. Clique em &ldquo;Adicionar contato&rdquo; se desejar incluir.
        </div>
      ) : (
        <div className="cadastro-contatos-list">
          {contatos.map((ct, idx) => {
            const errorMsg = errors[ct.localKey];
            const nomeId = `contato-nome-${ct.localKey}`;
            const cargoId = `contato-cargo-${ct.localKey}`;
            const telId = `contato-tel-${ct.localKey}`;
            const emailId = `contato-email-${ct.localKey}`;
            const principalId = `contato-principal-${ct.localKey}`;

            return (
              <div key={ct.localKey} className="cadastro-contato-card">
                <div className="cadastro-contato-card-head">
                  <div className="cadastro-contato-card-title">
                    <span>Contato {idx + 1}</span>
                    {ct.id ? (
                      <span className="badge badge-neutral">Salvo</span>
                    ) : (
                      <span className="badge">Novo</span>
                    )}
                  </div>
                  <label htmlFor={principalId} className="cadastro-checkbox-label">
                    <input
                      id={principalId}
                      type="checkbox"
                      checked={ct.principal}
                      disabled={disabled}
                      onChange={(event) =>
                        onChange(ct.localKey, 'principal', event.target.checked)
                      }
                    />
                    <span>Contato principal</span>
                  </label>
                </div>

                {errorMsg ? (
                  <p className="field-error" role="alert">
                    {IconAlert}
                    <span>{errorMsg}</span>
                  </p>
                ) : null}

                <div className="cadastro-form-grid">
                  <div className="field cadastro-col-6">
                    <label htmlFor={nomeId} className="field-label">
                      Nome do contato
                    </label>
                    <input
                      id={nomeId}
                      type="text"
                      className="input"
                      maxLength={200}
                      placeholder="Ex.: Fernanda Lemos"
                      value={ct.nome}
                      disabled={disabled}
                      onChange={(event) => onChange(ct.localKey, 'nome', event.target.value)}
                    />
                  </div>

                  <div className="field cadastro-col-6">
                    <label htmlFor={cargoId} className="field-label">
                      Cargo
                    </label>
                    <input
                      id={cargoId}
                      type="text"
                      className="input"
                      maxLength={200}
                      placeholder="Ex.: Diretora Comercial"
                      value={ct.cargo}
                      disabled={disabled}
                      onChange={(event) => onChange(ct.localKey, 'cargo', event.target.value)}
                    />
                  </div>

                  <div className="field cadastro-col-6">
                    <label htmlFor={telId} className="field-label">
                      Telefone
                    </label>
                    <input
                      id={telId}
                      type="text"
                      className="input mono"
                      maxLength={40}
                      placeholder="(27) 99000-0000"
                      value={ct.telefone}
                      disabled={disabled}
                      onChange={(event) => onChange(ct.localKey, 'telefone', event.target.value)}
                    />
                  </div>

                  <div className="field cadastro-col-6">
                    <label htmlFor={emailId} className="field-label">
                      E-mail
                    </label>
                    <input
                      id={emailId}
                      type="email"
                      className="input"
                      maxLength={320}
                      placeholder="contato@corretora.com.br"
                      value={ct.email}
                      disabled={disabled}
                      onChange={(event) => onChange(ct.localKey, 'email', event.target.value)}
                    />
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
