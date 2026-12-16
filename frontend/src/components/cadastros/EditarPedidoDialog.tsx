import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import {
  consultarCep,
  editarBancarios,
  editarPedido,
  lerBancariosMascarados,
  type Bancarios,
  type BancarioEntrada,
  type EditarPedido,
  type Pedido,
} from '../../pages/cadastros/api';
import { formatarCep, formatarCnpj, soDigitos } from '../../utils/documentos';
import { IconAlert, IconShield } from '../Icons';
import { ModalDialog } from '../ModalDialog';
import { mensagemErro } from './dialogos';
import { valorBR } from './SociosDialog';

// Spec 017m: endereço, contato/empresa e banco. CNPJ e razão social ficam só para leitura.
const TEXTOS = {
  cep: 'CEP',
  logradouro: 'Logradouro',
  numero: 'Número',
  complemento: 'Complemento',
  bairro: 'Bairro',
  cidade: 'Cidade',
  uf: 'UF',
  contato_nome: 'Nome do contato',
  email: 'E-mail',
  telefone: 'Telefone',
  whatsapp: 'WhatsApp',
  susep: 'SUSEP',
  inscricao_municipal: 'Inscrição municipal',
};
type CampoTexto = keyof typeof TEXTOS;
const ENDERECO: CampoTexto[] = ['cep', 'logradouro', 'numero', 'complemento', 'bairro', 'cidade', 'uf'];
const CONTATO: CampoTexto[] = [
  'contato_nome',
  'email',
  'telefone',
  'whatsapp',
  'susep',
  'inscricao_municipal',
];

// Mesmas opções do portal (portal/src/components/forms/cadastro/etapa-dados.tsx).
const MULTI_QUOTES = [
  'Não',
  'Agger/Aggilizador',
  'Quiver',
  'TEX/Teleport',
  'Segfy',
  'Segurolink',
  'Corretagem Fácil',
  'Infocap',
];
const SEGMENTS = [
  'Automóvel Individual',
  'Residencial',
  'Empresarial (abaixo de R$30MM de IS)',
  'Empresarial (acima de R$30MM de IS)',
  'RD Máquinas e Equipamentos',
  'Garantia',
  'Automóvel Frota',
  'Saúde e benefícios',
  'Consórcio',
];

/** Opções da lista mais os valores já gravados fora dela (não se perdem ao salvar). */
function opcoesCom(base: string[], gravados: string[]): string[] {
  return [...base, ...gravados.filter((g) => !base.includes(g))];
}

const mesmaLista = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

const BANCO = {
  banco_codigo: 'Banco (código)',
  agencia: 'Agência',
  agencia_digito: 'Dígito da agência',
  conta: 'Conta',
  digito: 'Dígito',
  pix_tipo: 'Tipo de chave PIX',
  pix_chave: 'Chave PIX',
};
type CampoBanco = keyof typeof BANCO;

const ROTULOS: Record<string, string> = {
  ...TEXTOS,
  ...BANCO,
  foco: 'Foco de negócio',
  multicalculo: 'Multicálculo',
  producao_ano: 'Produção do último ano',
  simples: 'Simples Nacional',
  aliquota_iss: 'Alíquota do ISS',
  bancario: 'Dados bancários',
};

type Simples = '' | 'sim' | 'nao';

function inicial(pedido: Pedido): Record<CampoTexto, string> {
  const textos = {} as Record<CampoTexto, string>;
  for (const campo of Object.keys(TEXTOS) as CampoTexto[]) {
    const valor = pedido[campo] ?? '';
    textos[campo] = campo === 'cep' && valor ? formatarCep(valor) : valor;
  }
  return textos;
}

function simplesDe(pedido: Pedido): Simples {
  return pedido.simples === null ? '' : pedido.simples ? 'sim' : 'nao';
}

export function EditarPedidoDialog({
  pedido,
  onClose,
  onRecarregar,
  onUnauthorized,
}: {
  pedido: Pedido;
  onClose: () => void;
  /** Recarrega o pedido depois de salvar. */
  onRecarregar: () => void;
  onUnauthorized: () => void;
}) {
  const [textos, setTextos] = useState(() => inicial(pedido));
  const [simples, setSimples] = useState<Simples>(() => simplesDe(pedido));
  const [aliquota, setAliquota] = useState(pedido.aliquota_iss ?? '');
  const [foco, setFoco] = useState<string[]>(() => pedido.foco ?? []);
  const [multi, setMulti] = useState<string[]>(() => pedido.multicalculo ?? []);
  const [producao, setProducao] = useState(() =>
    pedido.producao_ano === null || pedido.producao_ano === undefined ? '' : String(pedido.producao_ano),
  );
  const [mascarados, setMascarados] = useState<Bancarios | null | undefined>(undefined);
  const [trocarBanco, setTrocarBanco] = useState(false);
  const [banco, setBanco] = useState<Record<CampoBanco, string>>({
    banco_codigo: '',
    agencia: '',
    agencia_digito: '',
    conta: '',
    digito: '',
    pix_tipo: '',
    pix_chave: '',
  });
  const [erros, setErros] = useState<Record<string, string>>({});
  const [erro, setErro] = useState<string | null>(null);
  const [avisoCep, setAvisoCep] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const formId = useId();
  const prefixo = useId();
  const ultimoCep = useRef(soDigitos(pedido.cep ?? ''));
  const original = useRef({
    textos: inicial(pedido),
    simples: simplesDe(pedido),
    aliquota,
    foco: pedido.foco ?? [],
    multi: pedido.multicalculo ?? [],
    producao: producao,
  });

  useEffect(() => {
    const controller = new AbortController();
    lerBancariosMascarados(pedido.id, controller.signal)
      .then(setMascarados)
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setMascarados(null);
      });
    return () => controller.abort();
  }, [pedido.id, onUnauthorized]);

  const idDe = (campo: string) => `${prefixo}-${campo}`;

  const buscarCep = async (cep: string) => {
    setAvisoCep(null);
    try {
      const endereco = await consultarCep(cep);
      // Não apaga número e complemento já digitados.
      setTextos((atual) => ({
        ...atual,
        logradouro: endereco.logradouro || atual.logradouro,
        bairro: endereco.bairro || atual.bairro,
        cidade: endereco.cidade || atual.cidade,
        uf: endereco.uf || atual.uf,
      }));
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setAvisoCep(
        error instanceof ApiError && error.status === 404
          ? 'CEP não encontrado. Preencha o endereço à mão.'
          : 'Não foi possível buscar o CEP agora. Preencha o endereço à mão.',
      );
    }
  };

  const mudarTexto = (campo: CampoTexto, valor: string) => {
    const novo = campo === 'cep' ? formatarCep(valor) : valor;
    setTextos((atual) => ({ ...atual, [campo]: novo }));
    if (campo === 'cep') {
      const digitos = soDigitos(novo);
      if (digitos.length === 8 && digitos !== ultimoCep.current) {
        ultimoCep.current = digitos;
        void buscarCep(digitos);
      }
    }
  };

  const falhar = (error: unknown, acao: string) => {
    if (error instanceof ApiError && error.status === 401) {
      onUnauthorized();
      return;
    }
    if (error instanceof ApiError && error.status === 409) {
      setErro('O robô está trabalhando neste pedido. Espere a execução terminar e tente de novo.');
      return;
    }
    const campo = error instanceof ApiError && error.status === 422 ? error.campo : undefined;
    if (campo && ROTULOS[campo]) {
      setErros({ [campo]: `Revise o campo “${ROTULOS[campo]}”.` });
      setTimeout(() => document.getElementById(idDe(campo === 'bancario' ? 'banco_codigo' : campo))?.focus(), 0);
    }
    setErro(mensagemErro(error, acao, ROTULOS));
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const mudancas: EditarPedido = {};
    for (const campo of Object.keys(TEXTOS) as CampoTexto[]) {
      if (textos[campo].trim() !== original.current.textos[campo].trim()) {
        mudancas[campo] = textos[campo].trim() || null;
      }
    }
    if (simples !== original.current.simples) {
      mudancas.simples = simples === '' ? null : simples === 'sim';
    }
    const iss = simples === 'sim' ? aliquota.trim().replace(',', '.') : '';
    if (iss !== String(original.current.aliquota ?? '').trim() || 'simples' in mudancas) {
      if (iss && !Number.isFinite(Number(iss))) {
        setErros({ aliquota_iss: 'Informe um número entre 0,01 e 5.' });
        setErro(null);
        document.getElementById(idDe('aliquota_iss'))?.focus();
        return;
      }
      mudancas.aliquota_iss = iss ? Number(iss) : null;
    }
    if (!mesmaLista(foco, original.current.foco)) mudancas.foco = foco;
    if (!mesmaLista(multi, original.current.multi)) mudancas.multicalculo = multi;
    if (producao.trim() !== original.current.producao.trim()) {
      const valor = valorBR(producao);
      if (valor !== null && Number.isNaN(valor)) {
        setErros({ producao_ano: 'Informe um valor em reais, por exemplo 50.000,00.' });
        setErro(null);
        document.getElementById(idDe('producao_ano'))?.focus();
        return;
      }
      mudancas.producao_ano = valor;
    }
    const entradaBanco: BancarioEntrada | null = trocarBanco
      ? {
          banco_codigo: banco.banco_codigo.trim(),
          agencia: banco.agencia.trim(),
          conta: banco.conta.trim(),
          digito: banco.digito.trim(),
          agencia_digito: banco.agencia_digito.trim() || null,
        }
      : null;

    setEnviando(true);
    setErro(null);
    setErros({});
    try {
      if (Object.keys(mudancas).length > 0) {
        await editarPedido(pedido.id, mudancas);
      }
      if (entradaBanco) {
        try {
          await editarBancarios(pedido.id, entradaBanco);
        } catch (error: unknown) {
          // O PATCH já valeu: recarrega e mostra o erro do banco.
          if (Object.keys(mudancas).length > 0) {
            original.current = { textos, simples, aliquota, foco, multi, producao };
            onRecarregar();
          }
          falhar(error, 'salvar os dados bancários');
          return;
        }
      }
      onRecarregar();
      onClose();
    } catch (error: unknown) {
      falhar(error, 'salvar os dados do pedido');
    } finally {
      setEnviando(false);
    }
  };

  const campoTexto = (campo: CampoTexto) => (
    <div className="field" key={campo}>
      <label htmlFor={idDe(campo)} className="field-label">
        {TEXTOS[campo]}
      </label>
      <input
        id={idDe(campo)}
        type={campo === 'email' ? 'email' : 'text'}
        inputMode={campo === 'cep' || campo === 'telefone' || campo === 'whatsapp' ? 'numeric' : undefined}
        className={campo === 'cep' ? 'input mono' : 'input'}
        maxLength={campo === 'uf' ? 2 : 200}
        value={textos[campo]}
        onChange={(e) => mudarTexto(campo, e.target.value)}
        aria-invalid={erros[campo] ? 'true' : undefined}
        aria-describedby={erros[campo] ? `${idDe(campo)}-erro` : undefined}
        disabled={enviando}
      />
      {erros[campo] ? (
        <p id={`${idDe(campo)}-erro`} className="field-error">
          {IconAlert}
          <span>{erros[campo]}</span>
        </p>
      ) : null}
    </div>
  );

  const campoBanco = (campo: CampoBanco) => (
    <div className="field" key={campo}>
      <label htmlFor={idDe(campo)} className="field-label">
        {BANCO[campo]}
      </label>
      <input
        id={idDe(campo)}
        type="text"
        className="input mono"
        autoComplete="off"
        value={banco[campo]}
        onChange={(e) => setBanco((atual) => ({ ...atual, [campo]: e.target.value }))}
        aria-invalid={erros[campo] || erros.bancario ? 'true' : undefined}
        disabled={enviando}
      />
      {erros[campo] ? (
        <p className="field-error">
          {IconAlert}
          <span>{erros[campo]}</span>
        </p>
      ) : null}
    </div>
  );

  return (
    <ModalDialog
      open
      size="wide"
      title="Editar dados do pedido"
      description="CNPJ e razão social não mudam. Campos vazios ficam em branco no pedido."
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={enviando}>
            Cancelar
          </button>
          <button
            type="submit"
            form={formId}
            className="btn btn-primary"
            disabled={enviando}
            aria-busy={enviando}
          >
            {enviando ? 'Salvando…' : 'Salvar'}
          </button>
        </>
      }
    >
      <form id={formId} className="form-stack" onSubmit={onSubmit} noValidate>
        {erro ? (
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span>{erro}</span>
          </div>
        ) : null}
        <dl className="detail-grid">
          <div className="detail-field">
            <dt>Razão social</dt>
            <dd>{pedido.razao_social}</dd>
          </div>
          <div className="detail-field">
            <dt>CNPJ</dt>
            <dd className="mono">{formatarCnpj(pedido.cnpj)}</dd>
          </div>
        </dl>

        <h3 className="form-section-title">Endereço</h3>
        <div className="form-grid-3">{ENDERECO.map(campoTexto)}</div>
        {avisoCep ? (
          <p className="surface-card-desc" role="status">
            {avisoCep}
          </p>
        ) : null}

        <h3 className="form-section-title">Contato e empresa</h3>
        <div className="form-grid-3">
          {CONTATO.map(campoTexto)}
          <div className="field">
            <label htmlFor={idDe('simples')} className="field-label">
              Simples Nacional
            </label>
            <select
              id={idDe('simples')}
              className="select"
              value={simples}
              onChange={(e) => setSimples(e.target.value as Simples)}
              disabled={enviando}
            >
              <option value="">Não informado</option>
              <option value="sim">Sim</option>
              <option value="nao">Não</option>
            </select>
          </div>
          {simples === 'sim' ? (
            <div className="field">
              <label htmlFor={idDe('aliquota_iss')} className="field-label">
                Alíquota do ISS (%)
              </label>
              <input
                id={idDe('aliquota_iss')}
                type="text"
                inputMode="decimal"
                className="input"
                value={aliquota}
                onChange={(e) => setAliquota(e.target.value)}
                aria-invalid={erros.aliquota_iss ? 'true' : undefined}
                aria-describedby={erros.aliquota_iss ? `${idDe('aliquota_iss')}-erro` : undefined}
                disabled={enviando}
              />
              {erros.aliquota_iss ? (
                <p id={`${idDe('aliquota_iss')}-erro`} className="field-error">
                  {IconAlert}
                  <span>{erros.aliquota_iss}</span>
                </p>
              ) : null}
            </div>
          ) : null}
        </div>

        <h3 className="form-section-title">Perfil comercial</h3>
        {(
          [
            ['foco', 'Foco de negócio', SEGMENTS, foco, setFoco],
            ['multicalculo', 'Multicálculo', MULTI_QUOTES, multi, setMulti],
          ] as const
        ).map(([campo, titulo, base, valores, mudar]) => (
          <fieldset
            id={idDe(campo)}
            className="form-fieldset"
            key={campo}
            tabIndex={-1}
            aria-invalid={erros[campo] ? 'true' : undefined}
            aria-describedby={erros[campo] ? `${idDe(campo)}-erro` : undefined}
            disabled={enviando}
          >
            <legend className="field-label">{titulo}</legend>
            {opcoesCom(base, valores).map((opcao) => (
              <label className="cadastro-checkbox-label" key={opcao}>
                <input
                  type="checkbox"
                  checked={valores.includes(opcao)}
                  onChange={(e) =>
                    mudar(e.target.checked ? [...valores, opcao] : valores.filter((v) => v !== opcao))
                  }
                />
                <span>{opcao}</span>
              </label>
            ))}
            {erros[campo] ? (
              <p id={`${idDe(campo)}-erro`} className="field-error">{erros[campo]}</p>
            ) : null}
          </fieldset>
        ))}
        <div className="field">
          <label htmlFor={idDe('producao_ano')} className="field-label">
            Produção do último ano (R$)
          </label>
          <input
            id={idDe('producao_ano')}
            type="text"
            inputMode="decimal"
            className="input"
            value={producao}
            onChange={(e) => setProducao(e.target.value)}
            aria-invalid={erros.producao_ano ? 'true' : undefined}
            aria-describedby={erros.producao_ano ? `${idDe('producao_ano')}-erro` : undefined}
            disabled={enviando}
          />
          {erros.producao_ano ? (
            <p id={`${idDe('producao_ano')}-erro`} className="field-error">
              {IconAlert}
              <span>{erros.producao_ano}</span>
            </p>
          ) : null}
        </div>

        <h3 className="form-section-title">Banco</h3>
        {mascarados === undefined ? (
          <p className="surface-card-desc">Carregando dados bancários…</p>
        ) : mascarados ? (
          <dl className="detail-grid" aria-label="Dados bancários atuais (mascarados)">
            {(Object.keys(BANCO) as CampoBanco[]).map((campo) => (
              <div key={campo} className="detail-field">
                <dt>{BANCO[campo]}</dt>
                <dd className="mono">{mascarados[campo] ?? '—'}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="surface-card-desc">Sem dados bancários registrados.</p>
        )}
        <label className="cadastro-checkbox-label">
          <input
            type="checkbox"
            checked={trocarBanco}
            onChange={(e) => setTrocarBanco(e.target.checked)}
            disabled={enviando}
          />
          <span>{mascarados ? 'Trocar dados bancários' : 'Informar dados bancários'}</span>
        </label>
        {trocarBanco ? (
          <>
            <div className="alert alert-warn" role="note">
              {IconShield}
              <span>Digite todos os dados de novo. A troca fica registrada na auditoria.</span>
            </div>
            {erros.bancario ? (
              <p className="field-error">
                {IconAlert}
                <span>Preencha todos os dados da conta.</span>
              </p>
            ) : null}
            <div className="form-grid-3">
              {(['banco_codigo', 'agencia', 'agencia_digito', 'conta', 'digito'] as const).map(campoBanco)}
            </div>
          </>
        ) : null}
      </form>
    </ModalDialog>
  );
}
