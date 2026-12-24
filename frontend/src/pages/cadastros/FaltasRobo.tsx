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
  /^(socios?|responsavel)([_.]|$)|^(cpf|rg|rg_orgao|rg_uf|rg_emissao|nascimento|data_fundacao|capital_social|nome_fantasia|outra_corretora|outras_corretoras_cnpj)$|^retem_inss/;

export type Correcao =
  | { tipo: 'editar' | 'perguntas'; campo: string }
  | { tipo: 'socios' }
  | { tipo: 'secao'; id: 'sec-documentos' | 'sec-aceite' };

function correcao(onde: string): Correcao | null {
  const [secao, ...resto] = onde.split('.');
  // o domicílio fiscal da Zurich sai da inscrição municipal anexada
  if (secao === 'documentos' || onde === 'pedido.domicilio_fiscal') return { tipo: 'secao', id: 'sec-documentos' };
  if (secao !== 'pedido') return null;
  const nome = resto.join('.');
  if (nome === 'aceite') return { tipo: 'secao', id: 'sec-aceite' };
  const campo = APELIDOS[nome] ?? nome;
  if (EDITAR.has(campo)) return { tipo: 'editar', campo };
  if (PERGUNTAS.has(campo)) return { tipo: 'perguntas', campo };
  return SOCIOS.test(nome) ? { tipo: 'socios' } : null;
}

const ACAO: Record<Correcao['tipo'], string> = {
  editar: 'Corrigir',
  perguntas: 'Responder',
  socios: 'Abrir sócios',
  secao: 'Ir para a seção',
};

/** Faltas do par antes do disparo; `revisao`/`versao` mudam quando o pedido muda. */
export function useConferenciaRobo(
  parId: string,
  ativo: boolean,
  revisao: number,
  onUnauthorized: () => void,
) {
  const [estado, setEstado] = useState<{ faltas: Falta[]; erro: boolean }>({ faltas: [], erro: false });
  const [versao, setVersao] = useState(0);

  useEffect(() => {
    if (!ativo) return;
    const controller = new AbortController();
    lerConferencia(parId, controller.signal)
      .then((c) => {
        if (!controller.signal.aborted) setEstado({ faltas: c.faltas, erro: false });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) onUnauthorized();
        else setEstado({ faltas: [], erro: true });
      });
    return () => controller.abort();
  }, [parId, ativo, revisao, versao, onUnauthorized]);

  return {
    faltas: ativo ? estado.faltas : [],
    erro: ativo && estado.erro,
    refazer: () => setVersao((n) => n + 1),
  };
}

export function FaltasRobo({
  id,
  nome,
  faltas,
  erro,
  onTentar,
  onCorrigir,
}: {
  id: string;
  nome: string;
  faltas: Falta[];
  erro: boolean;
  onTentar: () => void;
  onCorrigir: (correcao: Correcao) => void;
}) {
  if (erro) {
    return (
      <div className="alert alert-warn" role="status">
        {IconWarning}
        <span style={{ flex: 1 }}>Não consegui conferir</span>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onTentar}>
          Tentar de novo
        </button>
      </div>
    );
  }
  if (faltas.length === 0) return null;
  return (
    <section id={id} className="cad-robo-falha" aria-label={`Falta para a ${nome}`}>
      <p>
        <strong>Falta para a {nome}</strong>
        <span className="cad-sub"> · o preparo fica desativado até resolver.</span>
      </p>
      <ul className="cad-docs">
        {faltas.map((f) => {
          const destino = correcao(f.onde);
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
                  aria-label={`${ACAO[destino.tipo]}: ${f.rotulo}`}
                  onClick={() => onCorrigir(destino)}
                >
                  {ACAO[destino.tipo]}
                </button>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
