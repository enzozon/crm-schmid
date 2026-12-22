import { useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { components } from '../../api/schema';

type Conferencia = components['schemas']['ConferenciaMetlife'];
const NOMES: Record<string, string> = {
  controladores: 'Controladores e PEP: completar e conferir as declarações.',
  aceite_metlife: 'Ciência da MetLife: obter o aceite no pedido.',
  documentos: 'Documentos: conferir os anexos indicados abaixo.',
  PJ_orgao_emissor: 'Órgão emissor', PJ_pais_emissor: 'País emissor',
  PJ_data_emissao: 'Data de emissão', PJ_seguradoras: 'Principais seguradoras',
  PJ_ramos: 'Principais ramos', PJ_tempo_susep: 'Tempo de habilitação na SUSEP',
  PJ_rendimento: 'Faixa patrimonial', PJ_faturamento: 'Faturamento mensal',
  PJ_endereco: 'Endereço de correspondência', PJ_bairro: 'Bairro', PJ_cidade: 'Cidade',
  PJ_uf: 'UF', PJ_cep: 'CEP', PJ_telefone_1: 'Telefone', PJ_celular: 'Celular',
  PJ_email: 'E-mail', PJ_email_confirmacao: 'Confirmação do e-mail',
  PJ_corretora_endereco: 'Endereço fiscal', PJ_corretora_bairro: 'Bairro fiscal',
  PJ_corretora_cidade: 'Cidade fiscal', PJ_corretora_uf: 'UF fiscal', PJ_corretora_cep: 'CEP fiscal',
  PJ_nome_completo: 'Titular da conta', PJ_banco: 'Nome do banco',
  PJ_numero_banco: 'Código do banco', PJ_agencia: 'Agência e dígito',
  PJ_conta_corrente: 'Conta corrente e dígito', PJ_razao_social: 'Razão social', PJ_cnpj: 'CNPJ',
};
const BLOQUEIOS: Record<string, string> = {
  homologacao_pendente: 'Homologação MetLife pendente. Envio real desabilitado.',
  documentacao_e_assinaturas_pendentes: 'Documentação e assinaturas ainda precisam de conferência.',
  documento_quarentena: 'Há anexos em verificação. Aguarde a liberação.',
  documento_recusado: 'Há anexos recusados. Substitua os arquivos antes de continuar.',
  sem_aceite: 'O pedido ainda não tem ciência da MetLife.',
  cadastro_duplicado: 'Confira o pedido duplicado antes de continuar.',
  status_crm_invalido: 'O status atual do cadastro não permite preparar o envio.',
};

type Props = { pedidoId: string; onUnauthorized: () => void; revisao?: number };

export function RoboMetlife({ revisao = 0, ...props }: Props) {
  return <ConferenciaDados key={`${props.pedidoId}:${revisao}`} {...props} />;
}

function ConferenciaDados({ pedidoId, onUnauthorized }: {
  pedidoId: string; onUnauthorized: () => void;
}) {
  const [resultado, setResultado] = useState<Conferencia | null>(null);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState(false);
  async function conferir() {
    setCarregando(true);
    setResultado(null);
    setErro(false);
    try {
      const r = await apiFetch(`/cadastros/pedidos/${pedidoId}/metlife/conferencia`);
      setResultado(await r.json() as Conferencia);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onUnauthorized();
      else setErro(true);
    } finally {
      setCarregando(false);
    }
  }
  return <div className="cad-robo">
    <p>Bot MetLife integrado para conferência. A homologação será feita antes de liberar o envio.</p>
    <button type="button" className="btn btn-secondary btn-sm" disabled={carregando}
      onClick={() => { void conferir(); }}>
      {carregando ? 'Conferindo dados…' : 'Conferir dados MetLife'}
    </button>
    {erro ? <p role="alert">Não foi possível conferir. Tente novamente.</p> : null}
    {resultado ? <div role="status">
      <p>{resultado.campos_mapeados.length} campos do pedido aproveitados nesta conferência parcial.</p>
      <ul>{resultado.bloqueios.map(b => <li key={b}>{BLOQUEIOS[b] ?? 'Conferência manual necessária.'}</li>)}</ul>
      {resultado.pendencias.length ? <>
        <p>Dados que ainda precisam ser completados ou mapeados:</p>
        <ul>{resultado.pendencias.map((p, i) => <li key={i}>{NOMES[p.campo] ?? 'Informação específica da MetLife'}</li>)}</ul>
      </> : null}
    </div> : null}
  </div>;
}
