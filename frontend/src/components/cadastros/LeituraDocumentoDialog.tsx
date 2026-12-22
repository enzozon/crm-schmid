import { useEffect, useId, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { rotuloTipoDocumento } from '../../pages/cadastros/AnexarDocumentoDialog';
import {
  MENSAGEM_LEITURA_OCUPADA,
  editarPedido,
  lerDocumentoPedido,
  type CampoDivergencia,
  type CampoLido,
  type Documento,
  type EditarPedido,
  type Pedido,
} from '../../pages/cadastros/api';
import { formatarCep, formatarCnpj, soDigitos } from '../../utils/documentos';
import { IconAlert } from '../Icons';
import { ModalDialog } from '../ModalDialog';

export const TIPOS_PDF_LEGIVEIS: ReadonlySet<string> = new Set([
  'cartao_cnpj',
  'comprovante_susep',
  'contrato_social',
]);

const EDITAVEIS: ReadonlySet<CampoDivergencia> = new Set(['susep', 'cep', 'cidade', 'uf']);

const ROTULO_CAMPO: Record<CampoDivergencia, string> = {
  razao_social: 'Razão social',
  cnpj: 'CNPJ',
  susep: 'SUSEP',
  cep: 'CEP',
  cidade: 'Cidade',
  uf: 'UF',
  situacao: 'Situação cadastral',
};

function formatarCampo(campo: CampoDivergencia, valor: string | null | undefined): string {
  if (!valor?.trim()) return '—';
  if (campo === 'cnpj') return formatarCnpj(valor);
  if (campo === 'cep') return formatarCep(valor);
  return valor;
}

function valorAtualPedido(pedido: Pedido, campo: CampoDivergencia): string {
  switch (campo) {
    case 'razao_social':
      return formatarCampo('razao_social', pedido.razao_social);
    case 'cnpj':
      return formatarCampo('cnpj', pedido.cnpj);
    case 'susep':
      return formatarCampo('susep', pedido.susep);
    case 'cep':
      return formatarCampo('cep', pedido.cep);
    case 'cidade':
      return formatarCampo('cidade', pedido.cidade);
    case 'uf':
      return formatarCampo('uf', pedido.uf);
    case 'situacao':
      return '—';
  }
}

function mensagemErroLeitura(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422) {
      if (error.detail === 'sem_texto') {
        return 'Este PDF não tem texto selecionável (foto ou digitalização). Confira e preencha os dados manualmente.';
      }
      if (error.detail === 'documento_ilegivel') {
        return 'Não foi possível ler este PDF (arquivo protegido por senha, corrompido ou acima do limite). Confira manualmente.';
      }
      if (error.detail === 'tipo_nao_lido') {
        return 'Este tipo de documento não possui leitura automática.';
      }
    }
    if (error.status === 404) {
      return 'Documento ou pedido não encontrado.';
    }
    if (error.status === 503 && error.detail === 'ocupado') {
      return MENSAGEM_LEITURA_OCUPADA;
    }
  }
  return 'Não foi possível ler o documento agora. Tente novamente.';
}

export function LeituraDocumentoDialog({
  pedido,
  documento,
  onClose,
  onRecarregar,
  onUnauthorized,
}: {
  pedido: Pedido;
  documento: Documento;
  onClose: () => void;
  onRecarregar: () => void;
  onUnauthorized: () => void;
}) {
  const [campos, setCampos] = useState<CampoLido[] | null>(null);
  const [lendo, setLendo] = useState(true);
  const [erroLeitura, setErroLeitura] = useState<string | null>(null);
  const [tentativa, setTentativa] = useState(0);

  const [marcados, setMarcados] = useState<Set<CampoDivergencia>>(() => new Set());
  const [salvando, setSalvando] = useState(false);
  const [erroSalvar, setErroSalvar] = useState<string | null>(null);

  const formId = useId();
  const prefixo = useId();

  useEffect(() => {
    let active = true;
    lerDocumentoPedido(pedido.id, documento.id)
      .then((resp) => {
        if (!active) return;
        setCampos(resp.campos);
        setMarcados(new Set());
        setErroLeitura(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setErroLeitura(mensagemErroLeitura(error));
      })
      .finally(() => {
        if (active) setLendo(false);
      });
    return () => {
      active = false;
    };
  }, [pedido.id, documento.id, tentativa, onUnauthorized]);

  const alternarCampo = (campo: CampoDivergencia, checked: boolean) => {
    setErroSalvar(null);
    setMarcados((prev) => {
      const next = new Set(prev);
      if (checked) next.add(campo);
      else next.delete(campo);
      return next;
    });
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!campos || salvando || marcados.size === 0) return;

    const mudancas: EditarPedido = {};
    for (const item of campos) {
      if (!marcados.has(item.campo) || !EDITAVEIS.has(item.campo)) continue;
      if (item.campo === 'cep') mudancas.cep = soDigitos(item.valor);
      else if (item.campo === 'susep') mudancas.susep = item.valor;
      else if (item.campo === 'cidade') mudancas.cidade = item.valor;
      else if (item.campo === 'uf') mudancas.uf = item.valor;
    }

    if (Object.keys(mudancas).length === 0) return;

    setSalvando(true);
    setErroSalvar(null);
    try {
      await editarPedido(pedido.id, mudancas);
      onRecarregar();
      onClose();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      if (error instanceof ApiError && error.status === 409) {
        setErroSalvar(
          error.detail === 'robo_em_execucao'
            ? 'O robô está trabalhando neste pedido. Espere terminar e tente novamente.'
            : 'Este pedido está encerrado e não pode mais ser editado.',
        );
        return;
      }
      if (error instanceof ApiError && error.status === 422 && error.campo) {
        const rotulo = ROTULO_CAMPO[error.campo as CampoDivergencia] ?? error.campo;
        setErroSalvar(`O valor proposto para “${rotulo}” não passou na validação do pedido.`);
        return;
      }
      setErroSalvar('Não foi possível salvar os campos selecionados. Tente novamente.');
    } finally {
      setSalvando(false);
    }
  };

  const temEditaveis = Boolean(campos?.some((c) => EDITAVEIS.has(c.campo)));

  return (
    <ModalDialog
      open
      size="wide"
      title={`Leitura do documento — ${rotuloTipoDocumento(documento.tipo)}`}
      description="Leitura local sem gravar nada automaticamente. Marque apenas os campos que deseja aplicar ao pedido."
      onClose={salvando ? () => {} : onClose}
      footer={
        campos && campos.length > 0 && temEditaveis ? (
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={onClose}
              disabled={salvando}
            >
              Cancelar
            </button>
            <button
              type="submit"
              form={formId}
              className="btn btn-primary"
              disabled={salvando || marcados.size === 0}
              aria-busy={salvando}
            >
              {salvando ? 'Salvando…' : 'Aplicar campos marcados'}
            </button>
          </>
        ) : (
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Fechar
          </button>
        )
      }
    >
      {lendo ? (
        <p className="surface-card-desc" role="status" aria-live="polite">
          Lendo texto do PDF…
        </p>
      ) : erroLeitura ? (
        <div className="form-stack">
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span>{erroLeitura}</span>
          </div>
          <div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setLendo(true);
                setErroLeitura(null);
                setTentativa((n) => n + 1);
              }}
            >
              Tentar novamente
            </button>
          </div>
        </div>
      ) : campos && campos.length === 0 ? (
        <p className="surface-card-desc">
          Nenhum campo foi identificado automaticamente neste PDF. Confira os dados manualmente.
        </p>
      ) : campos ? (
        <form id={formId} className="form-stack" onSubmit={onSubmit}>
          {erroSalvar ? (
            <div className="alert alert-error" role="alert">
              {IconAlert}
              <span>{erroSalvar}</span>
            </div>
          ) : null}

          <ul className="cad-leitura-lista" aria-label="Campos lidos do documento">
            {campos.map((c, idx) => {
              const editavel = EDITAVEIS.has(c.campo);
              const checkId = `${prefixo}-${c.campo}-${idx}`;
              const atual = valorAtualPedido(pedido, c.campo);
              const proposto = formatarCampo(c.campo, c.valor);

              return (
                <li key={`${c.campo}-${idx}`} className="cad-leitura-item">
                  <div className="cad-leitura-topo">
                    {editavel ? (
                      <label className="cadastro-checkbox-label" htmlFor={checkId}>
                        <input
                          id={checkId}
                          type="checkbox"
                          checked={marcados.has(c.campo)}
                          disabled={salvando}
                          onChange={(e) => alternarCampo(c.campo, e.target.checked)}
                        />
                        <strong>{ROTULO_CAMPO[c.campo]}</strong>
                      </label>
                    ) : (
                      <span>
                        <strong>{ROTULO_CAMPO[c.campo]}</strong>{' '}
                        <span className="badge badge-neutral">Apenas conferência</span>
                      </span>
                    )}
                    <span className="cad-sub tabular">Página {c.pagina}</span>
                  </div>

                  <dl className="detail-grid cad-leitura-comparacao">
                    <div className="detail-field">
                      <dt>Proposto pelo PDF</dt>
                      <dd className="mono">{proposto}</dd>
                    </div>
                    <div className="detail-field">
                      <dt>Valor atual no pedido</dt>
                      <dd className="mono">{atual}</dd>
                    </div>
                  </dl>

                  <p className="cad-sub" style={{ overflowWrap: 'anywhere' }}>
                    Trecho: “{c.trecho}”
                  </p>
                </li>
              );
            })}
          </ul>
        </form>
      ) : null}
    </ModalDialog>
  );
}
