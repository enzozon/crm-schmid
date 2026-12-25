import { useEffect, useState } from 'react';
import { ApiError } from '../../api/client';
import { IconWarning } from '../../components/Icons';
import { Link } from '../../router';
import { lerConferencia, type Falta } from './api';

// Spec 047: a lista do que falta vem toda do servidor; a tela só sabe onde cada `onde` se corrige.
const EDITAR = new Set([
  'cep', 'logradouro', 'numero', 'complemento', 'bairro', 'cidade', 'uf', 'contato_nome', 'email',
  'telefone', 'whatsapp', 'susep', 'inscricao_municipal', 'simples', 'aliquota_iss', 'foco',
  'multicalculo', 'producao_ano', 'banco_codigo', 'agencia', 'agencia_digito', 'conta', 'digito',
]);
const PERGUNTAS = new Set([
  'relacao_youse', 'relacao_youse_tipo', 'relacao_youse_nome', 'relacao_youse_area',
  'producao_zurich', 'patrimonio_liquido', 'linha_negocio_zurich', 'regime_tributario', 'pep',
  'ranking_seguradoras',
]);
// Nomes que os robôs usam para um campo que a tela chama de outro jeito.
const APELIDOS: Record<string, string> = {
  banco: 'banco_codigo',
  celular: 'whatsapp',
  solicitante_nome: 'contato_nome',
  solicitante_telefone: 'telefone',
  utiliza_multicalculo: 'multicalculo',
  producao_mercado: 'producao_ano',
  tributacao: 'regime_tributario',
  ranking: 'ranking_seguradoras',
  produto: 'linha_negocio_zurich',
};
const SOCIOS =
  /^(socios?|responsavel)([_.]|$)|^(tipo|quota|cpf|rg|rg_orgao|rg_uf|rg_emissao|nascimento|data_fundacao|capital_social|nome_fantasia|outra_corretora|outras_corretoras_cnpj)$|^retem_inss/;

export type Correcao =
  | { tipo: 'editar' | 'perguntas'; campo: string }
  | { tipo: 'socios' }
  | { tipo: 'aceite' }
  /** `socio`: posição (a partir de 1) ou o responsável. Sem `doc`, vai para a seção. */
  | { tipo: 'documento'; doc?: string; socio?: number | 'responsavel'; ausente?: boolean };

const DOCUMENTOS = new Set([
  'cartao_cnpj', 'comprovante_susep', 'contrato_social', 'inscricao_municipal', 'comprovante_bancario',
  'comprovante_endereco', 'declaracao_simples', 'declaracao_isencoes', 'documento_socios',
  'socio_rg', 'socio_cpf', 'socio_susep',
]);

function documento(nome: string, ausente: boolean): Correcao {
  // Bradesco: `socio_2.rg`; Suhai: `rg_socio` (sempre o responsável).
  const porPosicao = /^socio_(\d+)\.(rg|cpf|susep)$/.exec(nome);
  if (porPosicao) {
    return { tipo: 'documento', doc: `socio_${porPosicao[2]}`, socio: Number(porPosicao[1]), ausente };
  }
  const doResponsavel = /^(rg|cpf)_socio$/.exec(nome);
  if (doResponsavel) {
    return { tipo: 'documento', doc: `socio_${doResponsavel[1]}`, socio: 'responsavel', ausente };
  }
  return { tipo: 'documento', doc: DOCUMENTOS.has(nome) ? nome : undefined, ausente };
}

function correcao({ onde, codigo }: Falta): Correcao | null {
  const [secao, ...resto] = onde.split('.');
  const nome = resto.join('.');
  if (secao === 'documentos') return documento(nome, codigo === 'documento_ausente');
  // o domicílio fiscal da Zurich sai da inscrição municipal anexada
  if (onde === 'pedido.domicilio_fiscal') return documento('inscricao_municipal', false);
  if (secao !== 'pedido') return null;
  if (nome === 'aceite') return { tipo: 'aceite' };
  const campo = APELIDOS[nome] ?? nome;
  if (EDITAR.has(campo)) return { tipo: 'editar', campo };
  if (PERGUNTAS.has(campo)) return { tipo: 'perguntas', campo };
  return SOCIOS.test(nome) ? { tipo: 'socios' } : null;
}

const ACAO: Record<Correcao['tipo'], string> = {
  editar: 'Corrigir',
  perguntas: 'Responder',
  socios: 'Abrir sócios',
  aceite: 'Ir para a seção',
  documento: 'Ir para o anexo',
};

/** Faltas do par antes do disparo; `revisao`/`versao` mudam quando o pedido muda. */
export function useConferenciaRobo(
  parId: string,
  ativo: boolean,
  revisao: number,
  onUnauthorized: () => void,
) {
  // null enquanto a consulta da revisão atual não termina: falta antiga não bloqueia o preparo.
  const [resposta, setResposta] = useState<{ faltas: Falta[]; erro: boolean; falhou?: boolean } | null>(null);
  const [versao, setVersao] = useState(0);

  useEffect(() => {
    if (!ativo) return;
    const controller = new AbortController();
    lerConferencia(parId, controller.signal)
      .then((c) => {
        if (!controller.signal.aborted) setResposta({ faltas: c.faltas, erro: false });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) onUnauthorized();
        // `falhou`: erro inesperado, diferente do 503 "conferência indisponível"
        else setResposta({ faltas: [], erro: true, falhou: !(error instanceof ApiError && error.status === 503) });
      });
    return () => {
      controller.abort();
      setResposta(null);
    };
  }, [parId, ativo, revisao, versao, onUnauthorized]);

  return {
    resposta,
    conferindo: ativo && resposta === null,
    faltas: (ativo && resposta?.faltas) || [],
    erro: ativo && Boolean(resposta?.erro),
    refazer: () => setVersao((n) => n + 1),
  };
}

export function FaltasRobo({
  id,
  nome,
  resposta,
  conferindo,
  podeConfigurar,
  onTentar,
  onCorrigir,
}: {
  id: string;
  nome: string;
  resposta: { faltas: Falta[]; erro: boolean } | null;
  conferindo: boolean;
  podeConfigurar: boolean;
  onTentar: () => void;
  onCorrigir: (correcao: Correcao) => void;
}) {
  // Durante uma nova consulta o anúncio fica como está: só muda (e é lido) se o resultado mudar.
  const [anuncio, setAnuncio] = useState('');
  const novo = !resposta
    ? null
    : resposta.erro
      ? `Não consegui conferir o que falta para a ${nome}.`
      : resposta.faltas.length === 0
        ? `Nada falta para a ${nome}.`
        : `Falta para a ${nome}: ${resposta.faltas.map((f) => f.rotulo).join(', ')}.`;
  if (novo !== null && novo !== anuncio) setAnuncio(novo);

  return (
    <>
      <p className="sr-only" role="status" data-testid="faltas-anuncio">
        {anuncio}
      </p>
      {conferindo ? <p className="cad-sub">Conferindo o que falta…</p> : null}
      {resposta?.erro ? (
        <div className="alert alert-warn">
          {IconWarning}
          <span style={{ flex: 1 }}>Não consegui conferir</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onTentar}>
            Tentar de novo
          </button>
        </div>
      ) : null}
      {resposta && resposta.faltas.length > 0 ? (
    <section id={id} className="cad-robo-falha" aria-label={`Falta para a ${nome}`}>
      <p>
        <strong>Falta para a {nome}</strong>
        <span className="cad-sub"> · o preparo fica desativado até resolver.</span>
      </p>
      <ul className="cad-docs">
        {resposta.faltas.map((f) => {
          const destino = correcao(f);
          const acao =
            destino?.tipo === 'documento' && destino.ausente && destino.doc ? 'Anexar' : destino && ACAO[destino.tipo];
          const sabido = f.codigo === 'ja_cadastrado';
          return (
            <li key={`${f.codigo}:${f.onde}`}>
              <span>
                {f.rotulo}
                {sabido ? (
                  <span className="cad-sub"> · o CRM já tem registro de cadastro nesta seguradora.</span>
                ) : null}
              </span>
              {sabido ? (
                <Link className="btn btn-secondary btn-sm" to="/cadastros/acompanhamento">
                  Rever no Acompanhamento
                </Link>
              ) : f.onde.split('.')[0] === 'configuracao' && !podeConfigurar ? (
                <span className="cad-sub">Só o gestor altera as configurações: o gestor corrige.</span>
              ) : f.onde.split('.')[0] === 'configuracao' ? (
                <Link
                  className="btn btn-secondary btn-sm"
                  to="/cadastros/configuracao"
                  aria-label={`Abrir configurações: ${f.rotulo}`}
                >
                  Abrir configurações
                </Link>
              ) : destino ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  aria-label={`${acao}: ${f.rotulo}`}
                  onClick={() => onCorrigir(destino)}
                >
                  {acao}
                </button>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
      ) : null}
    </>
  );
}
