import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ApiError } from '../../api/client';
import { editarComplemento, type EditarComplemento, type Pedido } from '../../pages/cadastros/api';
import { IconAlert } from '../Icons';
import { ModalDialog } from '../ModalDialog';
import { mensagemErro } from './dialogos';
import { valorBR } from './SociosDialog';

type SimNao = '' | 'sim' | 'nao';
type Linha = { seguradora: string; percentual: string };

const paraSelect = (v: boolean | null | undefined): SimNao =>
  v === null || v === undefined ? '' : v ? 'sim' : 'nao';

const REGIMES = ['Simples Nacional', 'Lucro Presumido', 'Lucro Real'] as const;

// as 15 opções do portal da Zurich (#368)
const LINHAS_NEGOCIO = [
  'Afinidades',
  'Associações',
  'D&O',
  'E&O',
  'Engineering Lines',
  'Linhas Financeiras',
  'Responsabilidade Civil',
  'Vida',
  'Transporte (Marine)',
  'Frota',
  'Automóvel',
  'Outros',
  'Previdência',
  'Patrimonial',
  'Garantia (Surety)',
] as const;

const VALOR = 'Informe um valor em reais, zero ou maior, como 50.000,00.';
const MENSAGEM: Record<string, string> = {
  relacao_youse: 'Escolha sim ou não.',
  relacao_youse_tipo: 'Informe o tipo de relacionamento, com até 200 caracteres.',
  relacao_youse_nome: 'Informe o nome do funcionário, com até 200 caracteres.',
  relacao_youse_area: 'Informe a área do funcionário, com até 200 caracteres.',
  producao_zurich: VALOR,
  linha_negocio_zurich: 'Escolha uma das opções da lista.',
  pep: 'Escolha sim ou não.',
  regime_tributario: 'Escolha uma das opções da lista.',
  ranking_seguradoras: 'A soma dos percentuais precisa ser exatamente 100%.',
  patrimonio_liquido: VALOR,
};

function mensagemDoCampo(campo: string): string | undefined {
  const m = /^ranking_seguradoras\.\d+\.(\w+)$/.exec(campo);
  if (!m) return MENSAGEM[campo];
  return m[1] === 'percentual'
    ? 'Informe um percentual maior que 0 e até 100.'
    : 'Informe a seguradora, sem repetir.';
}

/** Spec 039: a equipe responde as perguntas do cadastro sem abrir os dados dos sócios. */
export function PerguntasDialog({
  pedido,
  onClose,
  onRecarregar,
  onUnauthorized,
  focar,
}: {
  pedido: Pedido;
  /** Pergunta a focar ao abrir. */
  focar?: string;
  onClose: () => void;
  onRecarregar: () => void;
  onUnauthorized: () => void;
}) {
  const [textos, setTextos] = useState({
    relacao_youse_tipo: pedido.relacao_youse_tipo ?? '',
    relacao_youse_nome: pedido.relacao_youse_nome ?? '',
    relacao_youse_area: pedido.relacao_youse_area ?? '',
    producao_zurich: pedido.producao_zurich ?? '',
    patrimonio_liquido: pedido.patrimonio_liquido ?? '',
  });
  const [relacao, setRelacao] = useState(paraSelect(pedido.relacao_youse));
  const [linha, setLinha] = useState<string>(pedido.linha_negocio_zurich ?? '');
  const [regime, setRegime] = useState<string>(pedido.regime_tributario ?? '');
  const [pep, setPep] = useState(paraSelect(pedido.pep));
  const ranking = pedido.ranking_seguradoras;
  const [temRanking, setTemRanking] = useState(paraSelect(ranking && ranking.length > 0));
  const [linhas, setLinhas] = useState<Linha[]>(
    ranking?.length
      ? ranking.map((r) => ({
          seguradora: r.seguradora,
          percentual: String(r.percentual).replace('.', ','),
        }))
      : [{ seguradora: '', percentual: '' }],
  );
  const [erros, setErros] = useState<Record<string, string>>({});
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const formId = useId();
  const prefixo = useId();
  const focarCampoRef = useRef<string | null>(focar ?? null);

  useEffect(() => {
    if (ocupado || !focarCampoRef.current) return;
    const alvo = focarCampoRef.current;
    focarCampoRef.current = null;
    // Os detalhes do relacionamento só existem com "Sim": sem eles, vai para a pergunta principal.
    (
      document.getElementById(`${prefixo}-${alvo}`) ??
      (alvo.startsWith('relacao_youse_') ? document.getElementById(`${prefixo}-relacao_youse`) : null)
    )?.focus();
  }, [ocupado, erros, prefixo]);

  const marcar = (campos: string[]) => {
    setErros(Object.fromEntries(campos.map((c) => [c, mensagemDoCampo(c) ?? ''])));
    setErro(campos.length === 1 ? 'Confira o campo marcado.' : 'Confira os campos marcados.');
    focarCampoRef.current = campos[0] ?? null;
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const invalidos: string[] = [];
    // só vai o que foi respondido: chave ausente não muda o que está gravado
    const dados: EditarComplemento = {};
    if (relacao) dados.relacao_youse = relacao === 'sim';
    if (relacao === 'sim') {
      for (const c of ['relacao_youse_tipo', 'relacao_youse_nome', 'relacao_youse_area'] as const) {
        dados[c] = textos[c].trim();
        if (!dados[c]) invalidos.push(c);
      }
    }
    for (const c of ['producao_zurich', 'patrimonio_liquido'] as const) {
      const valor = valorBR(textos[c]);
      if (Number.isNaN(valor)) invalidos.push(c);
      else if (valor !== null) dados[c] = valor;
    }
    if (regime) dados.regime_tributario = regime as (typeof REGIMES)[number];
    if (pep) dados.pep = pep === 'sim';
    if (linha) dados.linha_negocio_zurich = linha as (typeof LINHAS_NEGOCIO)[number];
    if (temRanking === 'nao') dados.ranking_seguradoras = [];
    if (temRanking === 'sim') {
      dados.ranking_seguradoras = linhas.map((l, i) => {
        const percentual = valorBR(l.percentual);
        if (!l.seguradora.trim()) invalidos.push(`ranking_seguradoras.${i}.seguradora`);
        if (!percentual || percentual > 100) invalidos.push(`ranking_seguradoras.${i}.percentual`);
        return { seguradora: l.seguradora.trim(), percentual: percentual ?? 0 };
      });
    }
    if (invalidos.length > 0) {
      marcar(invalidos);
      return;
    }
    if (Object.keys(dados).length === 0) {
      setErro('Responda pelo menos uma pergunta.');
      return;
    }
    setOcupado(true);
    setErro(null);
    setErros({});
    try {
      await editarComplemento(pedido.id, dados);
      onRecarregar();
      onClose();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else if (error instanceof ApiError && error.status === 409)
        setErro('O robô está trabalhando neste pedido. Espere a execução terminar e tente de novo.');
      else if (error instanceof ApiError && error.campo && mensagemDoCampo(error.campo))
        marcar([error.campo]);
      else setErro(mensagemErro(error, 'salvar as respostas'));
    } finally {
      setOcupado(false);
    }
  };

  const campo = (nome: string, rotulo: string, controle: (props: object) => ReactNode, dica?: string) => {
    const id = `${prefixo}-${nome}`;
    const descricao = [dica && `${id}-dica`, erros[nome] && `${id}-erro`].filter(Boolean).join(' ');
    return (
      <div className="field">
        <label htmlFor={id} className="field-label">{rotulo}</label>
        {controle({
          id,
          className: 'input',
          disabled: ocupado,
          'aria-invalid': erros[nome] ? true : undefined,
          'aria-describedby': descricao || undefined,
        })}
        {dica ? <p id={`${id}-dica`} className="field-hint">{dica}</p> : null}
        {erros[nome] ? (
          <p id={`${id}-erro`} className="field-error">
            {IconAlert}
            <span>{erros[nome]}</span>
          </p>
        ) : null}
      </div>
    );
  };
  const texto = (nome: keyof typeof textos, rotulo: string, dica?: string) =>
    campo(nome, rotulo, (props) => (
      <input
        {...props}
        autoComplete="off"
        maxLength={200}
        value={textos[nome]}
        onChange={(e) => setTextos((t) => ({ ...t, [nome]: e.target.value }))}
      />
    ), dica);
  const escolha = (
    nome: string,
    rotulo: string,
    valor: SimNao,
    mudar: (v: SimNao) => void,
    { nao = 'Não', respondida = false }: { nao?: string; respondida?: boolean } = {},
  ) =>
    campo(nome, rotulo, (props) => (
      <select {...props} value={valor} onChange={(e) => mudar(e.target.value as SimNao)}>
        {respondida ? null : <option value="">Não respondida</option>}
        <option value="sim">Sim</option>
        <option value="nao">{nao}</option>
      </select>
    ));
  const mudarLinha = (i: number, parte: Partial<Linha>) =>
    setLinhas((atual) => atual.map((l, j) => (j === i ? { ...l, ...parte } : l)));

  return (
    <ModalDialog
      open
      size="wide"
      title="Perguntas do cadastro"
      description="Respostas usadas pela Youse e pela Zurich. O que ficar sem resposta continua em aberto."
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={ocupado}>
            Cancelar
          </button>
          <button type="submit" form={formId} className="btn btn-primary" disabled={ocupado} aria-busy={ocupado}>
            {ocupado ? 'Salvando…' : 'Salvar respostas'}
          </button>
        </>
      }
    >
      {erro ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{erro}</span>
        </div>
      ) : null}
      <form id={formId} onSubmit={onSubmit} className="form-stack" noValidate>
        <div className="form-grid-3">
          {escolha('relacao_youse', 'Relacionamento com funcionário da Youse ou da CNP?', relacao, setRelacao, {
            respondida: pedido.relacao_youse !== null && pedido.relacao_youse !== undefined,
          })}
        </div>
        {relacao === 'sim' ? (
          <div className="form-grid-3">
            {texto('relacao_youse_tipo', 'Tipo de relacionamento')}
            {texto('relacao_youse_nome', 'Nome do funcionário')}
            {texto('relacao_youse_area', 'Área do funcionário')}
          </div>
        ) : null}
        <div className="form-grid-3">
          {texto('producao_zurich', 'Produção anual na Zurich (R$)', 'Ainda não produz: informe 0.')}
          {texto('patrimonio_liquido', 'Patrimônio líquido (R$)', 'Não é o capital social.')}
          {campo('linha_negocio_zurich', 'Principal linha de negócio na Zurich', (props) => (
            <select {...props} value={linha} onChange={(e) => setLinha(e.target.value)}>
              {pedido.linha_negocio_zurich ? null : <option value="">Não respondida</option>}
              {LINHAS_NEGOCIO.map((l) => (
                <option key={l} value={l}>{l}</option>
              ))}
            </select>
          ))}
        </div>
        <div className="form-grid-3">
          {campo('regime_tributario', 'Regime tributário', (props) => (
            <select {...props} value={regime} onChange={(e) => setRegime(e.target.value)}>
              {pedido.regime_tributario ? null : <option value="">Não respondida</option>}
              {REGIMES.map((r) => (
                <option key={r} value={r}>{r}</option>
              ))}
            </select>
          ))}
          {escolha('pep', 'Você ou algum sócio se enquadra como PEP (pessoa politicamente exposta)?', pep, setPep, {
            respondida: pedido.pep !== null && pedido.pep !== undefined,
          })}
          {escolha('ranking_seguradoras', 'Tem ranking de seguradoras?', temRanking, setTemRanking, {
            nao: 'Ainda não tem',
            respondida: ranking !== null && ranking !== undefined,
          })}
        </div>
        {temRanking === 'sim' ? (
          <fieldset className="form-fieldset">
            <legend className="form-section-title">Ranking de seguradoras (soma 100%)</legend>
            {linhas.map((l, i) => (
              <div className="form-grid-3" key={i}>
                {campo(`ranking_seguradoras.${i}.seguradora`, `Seguradora ${i + 1}`, (props) => (
                  <input {...props} maxLength={100} value={l.seguradora} onChange={(e) => mudarLinha(i, { seguradora: e.target.value })} />
                ))}
                {campo(`ranking_seguradoras.${i}.percentual`, `Percentual ${i + 1} (%)`, (props) => (
                  <input {...props} inputMode="decimal" value={l.percentual} onChange={(e) => mudarLinha(i, { percentual: e.target.value })} />
                ))}
                {linhas.length > 1 ? (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => {
                      setErros({}); // os índices mudam: o erro apontaria outra linha
                      setLinhas((atual) => atual.filter((_, j) => j !== i));
                    }}
                    disabled={ocupado}
                  >
                    Remover seguradora {i + 1}
                  </button>
                ) : null}
              </div>
            ))}
            {linhas.length < 10 ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setLinhas((atual) => [...atual, { seguradora: '', percentual: '' }])}
                disabled={ocupado}
              >
                Adicionar seguradora
              </button>
            ) : null}
          </fieldset>
        ) : null}
      </form>
    </ModalDialog>
  );
}
