import { useCallback, useEffect, useState } from 'react';
import { ApiError, apiFetch } from '../../api/client';
import type { Documento } from './api';
import { rotuloTipoDocumento } from './AnexarDocumentoDialog';

type Controlador = { nome: string; cpf: string; qualificacao: '' | 'Controlador' | 'Administrador' | 'Procurador'; pep: boolean | null; esclarecimento: string };
type Complemento = { dados_pj: Record<string, string | boolean>; controladores: Controlador[]; optou_contribuicao_sindical: boolean | null };
type Trabalho = { id: string; acao: string; situacao: string; motivo: string | null; resultado: { situacao?: string; registro_assinatura?: string; arquivo_tipo?: string; pendencias?: {campo: string; codigo: string}[] } | null };
type Estado = { fonte: string; acoes: Trabalho[]; preparo?: { situacao: string } | null; pendencias?: {campo: string; codigo: string}[] };
const CAMPOS: Record<string, string> = {
  PJ_orgao_emissor: 'Órgão emissor', PJ_pais_emissor: 'País emissor', PJ_data_emissao: 'Data de emissão',
  PJ_seguradoras: 'Principais seguradoras', PJ_ramos: 'Ramos de atuação', PJ_tempo_susep: 'Tempo de habilitação na SUSEP',
  PJ_rendimento: 'Faixa patrimonial', PJ_faturamento: 'Faturamento mensal', PJ_endereco: 'Endereço de correspondência',
  PJ_corretora_endereco: 'Endereço fiscal', PJ_corretora_bairro: 'Bairro fiscal', PJ_corretora_cidade: 'Cidade fiscal',
  PJ_corretora_uf: 'UF fiscal', PJ_corretora_cep: 'CEP fiscal', PJ_nome_completo: 'Titular da conta', PJ_banco: 'Banco',
  PJ_numero_banco: 'Código do banco', PJ_agencia: 'Agência com dígito', PJ_conta_corrente: 'Conta com dígito',
  PJ_ie: 'Inscrição estadual', PJ_pais_origem: 'País de origem', PJ_cademp: 'CADEMP', PJ_filial_local: 'Local das filiais',
};
const PERGUNTAS = [
  ['A corretora é estabelecida no Brasil?', 'PJ_estabelecida_brasil_sim', 'PJ_estabelecida_brasil_nao'],
  ['É subsidiária de empresa estrangeira?', 'PJ_subsidiaria_sim', 'PJ_subsidiaria_nao'],
  ['Possui filiais?', 'PJ_filiais_sim', 'PJ_filiais_nao'],
  ['Emite nota fiscal sobre serviços (ISS)?', 'PJ_iss_sim', 'PJ_iss_nao'],
] as const;
const ACOES: Record<string, string> = {
  validar_documentos: 'Validar documentos', confirmar_assinaturas: 'Conferir assinaturas',
  revogar_assinatura: 'Revogar conferência', rascunho_provisionamento: 'Criar rascunho de provisionamento',
};
const SITUACOES: Record<string,string> = { pendente: 'Na fila', rodando: 'Em execução', concluida: 'Concluída', erro: 'Falhou', cancelada: 'Cancelada', bloqueada: 'Bloqueada' };
const MOTIVOS: Record<string,string> = {
  formulario_original_pendente: 'O formulário original ainda não foi gerado. A geração aguarda homologação.',
  hash_divergente: 'Os dados mudaram. Atualize a conferência antes de continuar.',
  robo_parado: 'O serviço MetLife está desligado. Solicite sua inicialização ao responsável pelo CRM.',
  ja_na_fila: 'Já há uma ação em andamento neste pedido.', versao_divergente: 'Os complementos mudaram. Abra os dados novamente.',
  sem_aceite: 'Obtenha a ciência da MetLife no pedido.', lease_vencida: 'Execução interrompida. Confira antes de solicitar novamente.',
  cadastro_pendente: 'Complete e confira os dados específicos antes desta etapa.',
  destinatario_provisionamento_pendente: 'Falta o destinatário do provisionamento. O gestor preenche destinatario_provisionamento nos valores fixos da MetLife.',
  acao_expirada: 'A ação ficou mais de 24 horas na fila e expirou. Solicite novamente.',
  sem_permissao: 'A permissão de quem solicitou a ação mudou.',
};
const TIPOS = new Set(['formulario_assinado','comprovante_endereco','comprovante_bancario','contrato_social','ultima_alteracao','declaracao_sindical','declaracao_sindicato','comprovante_sindical']);
const novoControlador = (): Controlador => ({ nome: '', cpf: '', qualificacao: '', pep: null, esclarecimento: '' });

export function MetlifeFluxo({ parId, documentos, gestor, onUnauthorized }: {
  parId: string; documentos: Documento[]; gestor: boolean; onUnauthorized: () => void;
}) {
  const base = `/cadastros/pares/${parId}/metlife`;
  const [estado, setEstado] = useState<Estado | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [editar, setEditar] = useState(false);
  const [versao, setVersao] = useState(0);
  const [dados, setDados] = useState<Complemento>({ dados_pj: {}, controladores: [], optou_contribuicao_sindical: null });
  const [selecionados, setSelecionados] = useState<Record<string,string>>({});
  const [assinados, setAssinados] = useState(false);
  const [banco, setBanco] = useState(false);
  function falha(e: unknown) {
    if (e instanceof ApiError && e.status === 401) { onUnauthorized(); return; }
    const detalhe = e instanceof ApiError && typeof e.detail === 'string' ? e.detail : '';
    setErro(MOTIVOS[detalhe] ?? 'Não foi possível concluir. Atualize a fila e confira o pedido.');
  }
  const carregar = useCallback((signal?: AbortSignal) =>
    apiFetch(`${base}/estado`, { signal }).then(r => r.json()).then((dados: Estado) => { setEstado(dados); }), [base]);
  useEffect(() => {
    const c = new AbortController();
    void carregar(c.signal).catch(e => { if (!c.signal.aborted) falha(e); });
    return () => c.abort();
    // A identidade do par determina esta leitura; callbacks da página podem mudar a cada render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [carregar]);
  const ativa = (estado?.acoes.some(a => a.situacao === 'pendente' || a.situacao === 'rodando') ?? false) || ['pendente','rodando'].includes(estado?.preparo?.situacao ?? '');
  useEffect(() => {
    if (!ativa) return;
    const c = new AbortController();
    const timer = setInterval(() => { void carregar(c.signal).catch(() => {}); }, 5000);
    return () => { clearInterval(timer); c.abort(); };
  }, [ativa, carregar]);
  async function executar(tarefa: () => Promise<void>) {
    setOcupado(true); setErro(null);
    try { await tarefa(); await carregar(); } catch (e) { falha(e); }
    finally { setOcupado(false); }
  }
  async function abrirDados() {
    await executar(async () => {
      const r = await apiFetch(`${base}/dados`);
      const atual = await r.json() as { versao: number; dados: Partial<Complemento> };
      setVersao(atual.versao);
      setDados({ dados_pj: atual.dados.dados_pj ?? {}, controladores: atual.dados.controladores ?? [], optou_contribuicao_sindical: atual.dados.optou_contribuicao_sindical ?? null });
      setEditar(true);
    });
  }
  async function acao(nome: string, registro?: string) {
    if (!estado) return;
    await executar(async () => {
      await apiFetch(`${base}/acoes`, { method: 'POST', body: {
        acao: nome, versao_fonte: estado.fonte, documentos: selecionados,
        confirmar_conferencia: assinados, signatarios: assinados ? dados.controladores.map((_, i) => i + 1) : [],
        titularidade_bancaria_conferida: gestor && banco, registro_assinatura: registro ?? null,
      } });
    });
  }
  function campo(nome: string, valor: string | boolean) {
    setDados(d => ({ ...d, dados_pj: { ...d.dados_pj, [nome]: valor } }));
  }
  function controlador(i: number, valores: Partial<Controlador>) {
    setDados(d => ({ ...d, controladores: d.controladores.map((c, n) => n === i ? { ...c, ...valores } : c) }));
  }
  async function baixar(job: Trabalho) {
    await executar(async () => {
      const r = await apiFetch(`${base}/acoes/${job.id}/arquivo`);
      const url = URL.createObjectURL(await r.blob());
      try { const a = document.createElement('a'); a.href = url; a.download = `metlife-${job.id}.${job.resultado?.arquivo_tipo}`; a.click(); }
      finally { URL.revokeObjectURL(url); }
    });
  }
  const documentosMetlife = documentos.filter(d => TIPOS.has(d.tipo.replace(/^metlife_/, '')));
  const assinatura = estado?.acoes.find(a => a.resultado?.situacao === 'assinatura_confirmada' || a.resultado?.situacao === 'assinatura_revogada');
  return <section aria-label="Fluxo do bot MetLife">
    <h4>Fila e ações MetLife</h4>
    <p>Preparo e conferências são feitos no CRM. Gerar formulário/PDF, enviar documentos e consultar a seguradora aguardam homologação.</p>
    {erro ? <p role="alert">{erro}</p> : null}
    {estado?.preparo ? <p role="status">Preparo MetLife: {({ pendente: 'Na fila', rodando: 'Em execução', previa_pronta: 'Prévia pronta — envio bloqueado até homologação', revisao_manual: 'Complete os dados pendentes', bloqueado: 'Bloqueado', erro: 'Falhou' } as Record<string,string>)[estado.preparo.situacao] ?? 'Confira o pedido'}.</p> : null}
    {estado?.pendencias?.length ? <ul aria-label="Pendências do preparo MetLife">{estado.pendencias.map((p,i) => <li key={i}>{CAMPOS[p.campo] ?? (p.campo.startsWith('controladores') ? 'Controladores e PEP' : 'Confira os dados comuns e documentos do pedido')}</li>)}</ul> : null}
    <div className="cad-par-acoes">
      <button type="button" className="btn btn-secondary btn-sm" disabled={ocupado} onClick={() => { void executar(() => carregar()); }}>Atualizar fila MetLife</button>
      <button type="button" className="btn btn-secondary btn-sm" disabled={ocupado || ativa} onClick={() => { void executar(async () => { await apiFetch(`/cadastros/pares/${parId}/robo`, { method: 'POST' }); }); }}>Preparar MetLife na fila</button>
      {gestor ? <button type="button" className="btn btn-secondary btn-sm" disabled={ocupado || ativa} onClick={() => { void abrirDados(); }}>Dados específicos MetLife</button> : null}
    </div>
    {editar && gestor ? <form onSubmit={e => { e.preventDefault(); void executar(async () => {
      await apiFetch(`${base}/dados`, { method: 'PUT', body: { versao, dados } }); setEditar(false); setAssinados(false);
    }); }}>
      <p>Dados comuns são editados no pedido. Aqui entram apenas declarações específicas, sem presumir respostas.</p>
      <div className="detail-grid">{Object.entries(CAMPOS).map(([nome, rotulo]) => <label key={nome}>{rotulo}<input aria-label={rotulo} maxLength={2000} value={String(dados.dados_pj[nome] ?? '')} onChange={e => campo(nome, e.target.value)} /></label>)}</div>
      {PERGUNTAS.map(([rotulo, sim, nao]) => <label key={sim}>{rotulo}<select aria-label={rotulo} value={dados.dados_pj[sim] === true ? 'sim' : dados.dados_pj[nao] === true ? 'nao' : ''} onChange={e => { campo(sim, e.target.value === 'sim'); campo(nao, e.target.value === 'nao'); }}><option value="">Não respondida</option><option value="sim">Sim</option><option value="nao">Não</option></select></label>)}
      <label>Optou pela contribuição sindical?<select aria-label="Optou pela contribuição sindical?" value={dados.optou_contribuicao_sindical === null ? '' : String(dados.optou_contribuicao_sindical)} onChange={e => setDados(d => ({ ...d, optou_contribuicao_sindical: e.target.value === '' ? null : e.target.value === 'true' }))}><option value="">Não respondida</option><option value="true">Sim</option><option value="false">Não</option></select></label>
      {dados.controladores.map((c, i) => <fieldset key={i}><legend>Controlador {i + 1}</legend>
        <label>Nome<input aria-label={`Nome controlador ${i + 1}`} required value={c.nome} onChange={e => controlador(i, { nome: e.target.value })} /></label>
        <label>CPF<input aria-label={`CPF controlador ${i + 1}`} required autoComplete="off" value={c.cpf} onChange={e => controlador(i, { cpf: e.target.value })} /></label>
        <label>Qualificação<select required aria-label={`Qualificação controlador ${i + 1}`} value={c.qualificacao} onChange={e => controlador(i, { qualificacao: e.target.value as Controlador['qualificacao'] })}><option value="">Selecione</option>{['Controlador','Administrador','Procurador'].map(v => <option key={v}>{v}</option>)}</select></label>
        <label>PEP<select aria-label={`PEP controlador ${i + 1}`} value={c.pep === null ? '' : String(c.pep)} onChange={e => controlador(i, { pep: e.target.value === '' ? null : e.target.value === 'true' })}><option value="">Não respondido</option><option value="true">Sim</option><option value="false">Não</option></select></label>
        {c.pep ? <label>Esclarecimento<input required value={c.esclarecimento} onChange={e => controlador(i, { esclarecimento: e.target.value })} /></label> : null}
        <button type="button" onClick={() => setDados(d => ({ ...d, controladores: d.controladores.filter((_, n) => n !== i) }))}>Remover controlador {i + 1}</button>
      </fieldset>)}
      <button type="button" disabled={dados.controladores.length >= 4} onClick={() => setDados(d => ({ ...d, controladores: [...d.controladores, novoControlador()] }))}>Adicionar controlador</button>
      <button type="submit" className="btn btn-primary btn-sm" disabled={ocupado || ativa}>Salvar dados MetLife</button>
      <button type="button" onClick={() => setEditar(false)}>Fechar dados</button>
    </form> : null}
    <fieldset><legend>Anexos do pedido para conferência</legend>
      <p>Anexe os arquivos na seção Documentos do pedido. Somente PDFs liberados podem ser conferidos pelo bot.</p>
      {documentosMetlife.map(d => <label key={d.id}><input type="checkbox" disabled={d.situacao !== 'ok'} checked={Boolean(selecionados[d.id])} onChange={e => setSelecionados(s => { const copia = { ...s }; if (e.target.checked) copia[d.id] = d.tipo.replace(/^metlife_/, ''); else delete copia[d.id]; return copia; })} />{rotuloTipoDocumento(d.tipo)} — {d.situacao === 'ok' ? 'Liberado' : 'Pendente ou recusado'}</label>)}
      {!documentosMetlife.length ? <p>Nenhum anexo MetLife disponível.</p> : null}
    </fieldset>
    {gestor ? <>
      <label><input type="checkbox" checked={banco} onChange={e => setBanco(e.target.checked)} />Conferi que o comprovante bancário pertence à corretora deste pedido.</label>
      <label><input type="checkbox" checked={assinados} onChange={e => setAssinados(e.target.checked)} />Conferi no PDF selecionado a assinatura de todos os controladores informados nos dados MetLife.</label>
      <p>Para conferir assinaturas, abra os dados específicos e confira os controladores salvos.</p>
    </> : null}
    <div className="cad-par-acoes">
      {Object.entries(ACOES).filter(([a]) => a !== 'revogar_assinatura' && (gestor || a === 'validar_documentos')).map(([nome, rotulo]) => <button key={nome} type="button" className="btn btn-secondary btn-sm" disabled={!estado || ocupado || ativa || (nome === 'confirmar_assinaturas' && (!assinados || !dados.controladores.length))} onClick={() => { void acao(nome); }}>{rotulo}</button>)}
      {gestor && assinatura?.resultado?.situacao === 'assinatura_confirmada' ? <button type="button" disabled={ocupado || ativa} onClick={() => { void acao('revogar_assinatura', assinatura.resultado?.registro_assinatura); }}>Revogar conferência</button> : null}
      {['Gerar formulário/PDF', 'Enviar documentos MetLife', 'Consultar cadastro MetLife'].map(rotulo => <button key={rotulo} type="button" disabled title="Homologação MetLife pendente">{rotulo}</button>)}
    </div>
    <ul aria-label="Histórico de ações MetLife">{estado?.acoes.map(job => <li key={job.id}>
      {ACOES[job.acao] ?? 'Ação MetLife'} — {SITUACOES[job.situacao] ?? 'Conferir'}
      {job.motivo ? <p>{MOTIVOS[job.motivo] ?? 'Ação interrompida. Confira os dados e documentos antes de repetir.'}</p> : null}
      {job.resultado?.situacao === 'documentacao_pendente' ? <p>Documentação pendente. Confira os anexos e o formulário original.</p> : null}
      {job.resultado?.situacao === 'assinatura_confirmada' ? <p>Conferência das assinaturas registrada.</p> : null}
      {gestor && job.resultado?.arquivo_tipo ? <button type="button" onClick={() => { void baixar(job); }}>Baixar artefato MetLife</button> : null}
      {gestor && job.situacao === 'pendente' ? <button type="button" disabled={ocupado} onClick={() => { void executar(async () => { await apiFetch(`${base}/acoes/${job.id}/cancelar`, { method: 'POST' }); }); }}>Cancelar ação MetLife</button> : null}
    </li>)}</ul>
  </section>;
}
