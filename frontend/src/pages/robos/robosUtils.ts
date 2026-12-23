import { useEffect, useRef, useSyncExternalStore, type RefObject } from 'react';
import type {
  Cartao,
  Catalogo,
  EtapaPedido,
  EtapasRobo,
  ItemFila,
  MotivoInfo,
  Motivos,
  NomeRobo,
  ResultadoRodada,
  Rodada,
  SeteDiasRobo,
  VersaoRobo,
} from './api';

export const NOME: Record<NomeRobo, string> = {
  youse: 'Youse',
  zurich: 'Zurich',
  metlife: 'MetLife',
  excelsior: 'Excelsior',
  suhai: 'Suhai',
  bradesco_cadastro: 'Bradesco',
  mapfre: 'MAPFRE',
  bradesco: 'Coleta Bradesco',
  canario: 'Teste diário',
  backup: 'Cópia de segurança',
};

export const NOME_FONTE: Record<string, string> = {
  coleta_justos: 'Coleta Justos',
  leitura_youse: 'Leitura Youse',
  leitura_suhai: 'Leitura Suhai',
  leitura_justos: 'Leitura Justos',
  leitura_ezze: 'Leitura Ezze',
  leitura_zurich: 'Leitura Zurich',
  leitura_mapfre: 'Leitura MAPFRE',
};

export function funcaoFonte(fonte: { id: string; grupo: string }): string {
  return fonte.grupo === 'coleta'
    ? 'Lê o extrato da Justos para a produção.'
    : 'Lê a lista de corretoras do portal para a nossa base.';
}

export const FUNCAO: Record<NomeRobo, string> = {
  metlife: 'Prepara os dados e as ações locais MetLife; portal aguardando homologação.',
  youse: 'Preenche o cadastro da corretora no portal da Youse para conferência.',
  zurich: 'Confere dados e documentos para cadastro na Zurich, sem envio ao portal.',
  excelsior: 'Preenche a ficha e anexa documentos das corretoras no portal da Excelsior.',
  suhai: 'Preenche o formulário de cadastro no site da Suhai.',
  bradesco_cadastro: 'Preenche a ficha cadastral e anexa documentos no portal do Bradesco.',
  mapfre: 'Prepara dados e documentos de cadastro de corretoras para a MAPFRE.',
  bradesco: 'Baixa relatórios diários de produção no portal do Bradesco.',
  canario: 'Faz um teste rápido sem envio real para checar se o site mudou.',
  backup: 'Salva uma cópia automática dos dados e documentos do sistema.',
};

export const PASSOS_ROBO: Record<NomeRobo, readonly string[]> = {
  metlife: ['Recebe pedidos prontos na fila.', 'Confere complementos e documentos no CRM.',
    'Controla assinaturas e cria rascunho de provisionamento.', 'Geração e envio aguardam homologação.'],
  youse: [
    'Consulta a disponibilidade do CNPJ na Youse.',
    'Preenche os dados do pedido e confere os campos na página.',
    'Para na prévia. O envio ao portal aguarda homologação.',
  ],
  zurich: [
    'Pega os pedidos selecionados em Pronto para disparar.',
    'Confere os documentos, os dados bancários e a inscrição municipal.',
    'Prepara a prévia documental e indica os campos que precisam de correção.',
    'O envio ao portal aguarda a homologação com uma corretora autorizada.',
  ],
  excelsior: [
    'Pega os pedidos marcados em Pronto para disparar.',
    'Abre o site da Excelsior e preenche dados da corretora e dos sócios.',
    'Anexa os documentos e avança até a tela de conferência.',
    'Para na prévia e avisa você. Nada é enviado sem aprovação na página do pedido.',
  ],
  suhai: [
    'Pega os pedidos marcados em Pronto para disparar.',
    'Acessa o formulário de cadastro no site da Suhai.',
    'Preenche os dados cadastrais e anexa os documentos exigidos.',
    'Para na tela de prévia para você revisar e aprovar no pedido.',
  ],
  bradesco_cadastro: [
    'Pega os pedidos marcados em Pronto para disparar.',
    'Entra no portal do Bradesco e confere se o CNPJ já possui cadastro.',
    'Preenche a ficha cadastral e anexa os documentos da corretora.',
    'Para na prévia antes de finalizar para você conferir no pedido.',
  ],
  mapfre: [
    'Pega os pedidos marcados em Pronto para disparar.',
    'Monta a ficha e reúne a documentação exigida pela MAPFRE.',
    'Confere os anexos e prepara o resumo do envio.',
    'Para na prévia para você conferir no pedido antes de qualquer envio.',
  ],
  bradesco: [
    'Acessa o portal do Bradesco com a credencial configurada.',
    'Consulta os relatórios diários de produção disponíveis.',
    'Baixa e registra os arquivos novos na área de produção.',
    'Encerra a rodada e informa se algum relatório ficou indisponível.',
  ],
  canario: [
    'Abre o site da seguradora em modo de verificação.',
    'Checa se os campos e botões principais continuam no mesmo lugar.',
    'Fecha a sessão sem enviar nem gravar nenhum cadastro.',
    'Registra se o portal mudou para avisar a equipe cedo.',
  ],
  backup: [
    'Inicia automaticamente de madrugada, fora do expediente.',
    'Gera uma cópia criptografada do banco de dados e dos documentos.',
    'Confere a integridade do arquivo salvo.',
    'Registra o horário de conclusão no painel dos robôs.',
  ],
};

export const ROTULO_ETAPA: Record<EtapaPedido, string> = {
  falta_dado: 'Falta dado ou documento',
  pronto: 'Pronto para disparar',
  previa: 'Prévia para aprovar',
  esperando: 'Esperando a seguradora',
};

export function rotuloEtapa(robo: NomeRobo | 'todos', etapa: EtapaPedido): string {
  if (etapa === 'previa') {
    if (robo === 'zurich') return 'Prévia documental';
    if (robo === 'youse') return 'Prévia para conferir';
  }
  return ROTULO_ETAPA[etapa];
}

/** Para abas e lugares estreitos. */
export const ROTULO_CURTO: Record<EtapaPedido, string> = {
  falta_dado: 'Falta dado',
  pronto: 'Pronto',
  previa: 'Prévia',
  esperando: 'Esperando',
};

export function caminhoPipeline(robo: NomeRobo | 'todos', etapa: EtapaPedido): string {
  return `/robos/pedidos?robo=${robo}&etapa=${etapa}`;
}

export const RESULTADO_RODADA: Record<ResultadoRodada, string> = {
  ok: 'Tudo certo',
  parcial: 'Com ressalva',
  erro: 'Falhou',
};

const MOTIVO_FILA: Record<string, string> = {
  sem_aceite: 'falta o corretor aceitar o termo da seguradora',
  divergencia_bloqueia: 'há divergência de CNPJ ou situação na Receita que impede o preparo',
  enviado_por_fora: 'foi enviado por fora do CRM e não entra na fila do robô',
  status_invalido: 'o pedido saiu de pronto para envio',
  robo_indisponivel: 'não há robô para esta seguradora',
  robo_pausado: 'o disparo deste robô está pausado',
  robo_parado: 'o serviço deste robô está desligado',
  ja_na_fila: 'já estava na fila',
  previa_pronta: 'a prévia já está pronta',
  par_nao_encontrado: 'o pedido mudou de etapa ou não está mais disponível',
  envio_sem_reconciliacao: 'Confirme com a seguradora se o envio chegou',
  falta_dado: 'falta completar ou conferir dados do pedido',
  conferencia_indisponivel: 'não foi possível conferir o pedido agora; tente de novo',
};

const NOME_DOCUMENTO_FALTA: Record<string, string> = {
  cartao_cnpj: 'Cartão CNPJ',
  comprovante_susep: 'Comprovante SUSEP',
  contrato_social: 'Contrato social',
  comprovante_endereco: 'Comprovante de endereço',
  inscricao_municipal: 'Inscrição municipal',
  documento_socios: 'Documento dos sócios',
  socio_rg: 'RG de sócio',
  socio_cpf: 'CPF de sócio',
  socio_susep: 'Habilitação SUSEP de sócio',
  comprovante_bancario: 'Comprovante bancário',
  declaracao_simples: 'Declaração do Simples',
  declaracao_isencoes: 'Declaração de isenções',
  documentos_adicionais: 'Documentos adicionais',
};

function pareceCodigoTecnico(texto: string): boolean {
  return /^[a-z0-9_.:-]+$/i.test(texto.trim());
}

/** Traduz os códigos de `faltas` (regra 3 da spec 035) para português simples, sem código técnico. */
export function descreverFaltas(faltas: readonly string[]): string {
  if (faltas.length === 0 || (faltas.length === 1 && faltas[0] === 'conferencia')) {
    return 'Está completo. Confira e marque como pronto para envio.';
  }
  // Frase própria no fim: não entra na enumeração "a, b e c".
  if (faltas.includes('confirmar_planilha')) {
    const outras = faltas.filter((f) => f !== 'confirmar_planilha');
    const aviso =
      "A planilha dizia 'em processo'. Confirme se o cadastro já foi iniciado na seguradora.";
    return outras.length > 0 ? `${descreverFaltas(outras)} ${aviso}` : aviso;
  }
  const itens: string[] = [];
  for (const codigo of faltas) {
    let texto: string;
    if (codigo === 'aceite') {
      texto = 'Aceite do termo da seguradora';
    } else if (codigo === 'divergencia') {
      texto = 'Divergência de CNPJ ou situação na Receita';
    } else if (codigo === 'relacionamento') {
      texto = 'Declaração de relacionamento com funcionário da Youse ou da CNP';
    } else if (codigo === 'socios') {
      texto = 'Cadastro dos sócios';
    } else if (codigo === 'conferencia') {
      texto = 'Está completo. Confira e marque como pronto para envio';
    } else if (codigo.startsWith('documento:')) {
      const tipo = codigo.slice('documento:'.length);
      const nomeDoc =
        NOME_DOCUMENTO_FALTA[tipo] ??
        `Documento (${tipo.replaceAll('_', ' ').trim() || 'obrigatório'})`;
      texto = nomeDoc;
    } else if (pareceCodigoTecnico(codigo)) {
      const limpo = codigo.replaceAll('_', ' ').trim();
      texto = limpo ? limpo[0]!.toUpperCase() + limpo.slice(1) : 'Pendência para conferir no pedido';
    } else {
      texto = codigo;
    }
    if (!itens.includes(texto)) {
      itens.push(texto);
    }
  }
  if (itens.length === 1) return `${itens[0]}.`;
  return `${itens.slice(0, -1).join(', ')} e ${itens[itens.length - 1]}.`;
}

/** Motivo da recusa em português; nunca exibe código técnico cru. */
export function motivoFila(motivo: string, robo: NomeRobo, catalogo: Catalogo): string {
  const direto = MOTIVO_FILA[motivo];
  if (direto) return direto;
  const guia = catalogo[`${robo}.${motivo}`] ?? catalogo[motivo];
  if (guia) return guia.titulo;
  if (pareceCodigoTecnico(motivo)) {
    return 'motivo ainda não catalogado; confira o pedido';
  }
  return motivo;
}

/** Motivo de um pedido ignorado no lote; com `falta_dado`, diz o que falta. */
export function motivoRecusado(
  { motivo, faltas }: { motivo: string; faltas?: { rotulo: string }[] | null },
  robo: NomeRobo,
  catalogo: Catalogo,
): string {
  if (motivo === 'falta_dado' && faltas?.length) {
    return `falta: ${[...new Set(faltas.map((f) => f.rotulo))].join(', ')}`;
  }
  return motivoFila(motivo, robo, catalogo);
}

/** Orientação amigável do catálogo para um código de falha, sem expor código técnico. */
export function orientacaoDoCodigo(
  codigo: string | null | undefined,
  robo: NomeRobo,
  catalogo: Catalogo,
  tituloFallback?: string | null,
): { titulo: string; porque: string; oQueFazer: string } {
  if (codigo) {
    const guia = catalogo[`${robo}.${codigo}`] ?? catalogo[codigo];
    if (guia && guia.titulo !== codigo) {
      return {
        titulo: guia.titulo,
        porque: guia.o_que_aconteceu,
        oQueFazer: guia.como_corrigir,
      };
    }
    const conhecido = MOTIVO_FILA[codigo];
    if (conhecido) {
      return {
        titulo: conhecido,
        porque: `${conhecido}.`,
        oQueFazer: 'Confira o pedido e tente novamente quando estiver pronto.',
      };
    }
  }
  const tituloLimpo =
    tituloFallback && tituloFallback !== codigo && !pareceCodigoTecnico(tituloFallback)
      ? tituloFallback
      : 'Falha registrada pelo robô';
  return {
    titulo: tituloLimpo,
    porque: `${tituloLimpo}.`,
    oQueFazer: 'Confira os prints da rodada ou avise o suporte.',
  };
}

/** Por que o pedido voltou a esperar; null se a última preparação dele não falhou. */
export function falhaPreparo(item: ItemFila, robo: NomeRobo, catalogo: Catalogo): string | null {
  if (item.situacao !== 'esperando' || !item.preparo_situacao || item.preparo_situacao === 'previa_pronta') {
    return null;
  }
  return item.preparo_motivo ? motivoFila(item.preparo_motivo, robo, catalogo) : 'o robô não registrou o motivo';
}

export function ehEtapasValidas(etapas: EtapasRobo | null | undefined): etapas is EtapasRobo {
  return (
    typeof etapas === 'object' &&
    etapas !== null &&
    Number.isFinite(etapas.falta_dado) &&
    Number.isFinite(etapas.pronto) &&
    Number.isFinite(etapas.previa) &&
    Number.isFinite(etapas.esperando)
  );
}

export function ehSeteDiasValido(seteDias: SeteDiasRobo | null | undefined): seteDias is SeteDiasRobo {
  return (
    typeof seteDias === 'object' &&
    seteDias !== null &&
    Number.isFinite(seteDias.preparados) &&
    Number.isFinite(seteDias.enviados) &&
    Number.isFinite(seteDias.falhas)
  );
}

/** Formata a versão do robô exatamente como na regra 9 da spec 035. */
export function formatarVersaoRobo(versao: VersaoRobo | null | undefined): {
  texto: string;
  tom: 'neutral' | 'warn';
} {
  if (
    !versao ||
    typeof versao.codigo !== 'string' ||
    typeof versao.data !== 'string' ||
    typeof versao.atual !== 'boolean'
  ) {
    return { texto: 'Versão não informada', tom: 'neutral' };
  }
  const codigo = versao.codigo.trim();
  const dataMatch = /^(\d{4})-(\d{2})-(\d{2})/.exec(versao.data);
  if (!codigo || !dataMatch) {
    return { texto: 'Versão não informada', tom: 'neutral' };
  }
  if (!versao.atual) {
    return { texto: 'Versão antiga: precisa reiniciar', tom: 'warn' };
  }
  return { texto: `Versão ${codigo}, de ${dataMatch[3]}/${dataMatch[2]}`, tom: 'neutral' };
}

export function ehRobo(robo: string): robo is NomeRobo {
  return Object.hasOwn(NOME, robo);
}

export function abortado(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export function contar(n: number, um: string, varios: string): string {
  return `${n} ${n === 1 ? um : varios}`;
}

const FUSO = 'America/Sao_Paulo';
const DIA = new Intl.DateTimeFormat('en-CA', { timeZone: FUSO, year: 'numeric', month: '2-digit', day: '2-digit' });
const HORA = new Intl.DateTimeFormat('pt-BR', { timeZone: FUSO, hour: '2-digit', minute: '2-digit' });
const DIA_MES = new Intl.DateTimeFormat('pt-BR', { timeZone: FUSO, day: '2-digit', month: '2-digit' });

/** AAAA-MM-DD em São Paulo. */
export function diaEmSaoPaulo(quandoData = new Date()): string {
  return DIA.format(quandoData);
}

/** HH:MM em São Paulo. */
export function horaEmSaoPaulo(instante: number): string {
  return HORA.format(new Date(instante));
}

/** "Hoje, 11:06", "Ontem, 06:00", "Amanhã, 07:30" ou "13/12, 06:00". */
export function quando(iso: string, agora = new Date()): string {
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return 'Sem registro de data';
  const diferenca = Math.round(
    (Date.parse(diaEmSaoPaulo(data)) - Date.parse(diaEmSaoPaulo(agora))) / 86_400_000,
  );
  const dia = { [-1]: 'Ontem', 0: 'Hoje', 1: 'Amanhã' }[diferenca] ?? DIA_MES.format(data);
  return `${dia}, ${HORA.format(data)}`;
}

export function formatarDuracao(segundos: number): string {
  if (!Number.isFinite(segundos) || segundos < 0) return 'sem registro';
  const total = Math.round(segundos);
  if (total < 60) return `${total} s`;
  const min = Math.floor(total / 60);
  const seg = total % 60;
  if (min < 60) return seg > 0 ? `${min} min ${seg} s` : `${min} min`;
  const horas = Math.floor(min / 60);
  const minRest = min % 60;
  return minRest > 0 ? `${horas} h ${minRest} min` : `${horas} h`;
}

export function proximaVez(cartao: Cartao): string {
  if (cartao.estado === 'parado') return 'Quando voltar ao ar';
  return cartao.proxima_execucao ? quando(cartao.proxima_execucao) : 'Automática sem horário fixo';
}

/** Os robôs gravam resumos curtos e técnicos; aqui viram frase simples. */
export function fraseRodada({ resumo, resultado }: Pick<Rodada, 'resumo' | 'resultado'>): string {
  const ok = resultado === 'ok';
  if (/^prévia: 1 par\b/.test(resumo)) {
    return ok ? 'Preparou a prévia de 1 pedido.' : 'Não concluiu a prévia de 1 pedido.';
  }
  if (/^envio: 1 par\b/.test(resumo)) {
    return ok ? 'Enviou 1 pedido aprovado à seguradora.' : 'Não concluiu o envio de 1 pedido aprovado.';
  }
  const coleta = /^coleta \S+: (\d+) arquivo/.exec(resumo);
  if (coleta) {
    const arquivos = contar(Number(coleta[1]), 'arquivo baixado', 'arquivos baixados');
    return ok ? `Buscou os relatórios: ${arquivos}.` : `Não concluiu a busca dos relatórios: ${arquivos}.`;
  }
  const teste = /^canário: (\d+) de (\d+) ok/.exec(resumo);
  if (teste) return ok ? 'O site abriu e continua igual.' : 'O site não passou no teste.';
  if (/^backup diário:/.test(resumo)) return ok ? 'Guardou a cópia do dia.' : 'Não terminou a cópia do dia.';
  if (pareceCodigoTecnico(resumo)) {
    return ok ? 'Rodada concluída.' : 'A rodada terminou com falha.';
  }
  return resumo;
}

export function resolverMotivo(rodada: Rodada, motivos: Motivos, catalogo: Catalogo = {}): MotivoInfo | null {
  if (rodada.motivo) {
    const info = rodada.motivo_info ?? motivos[rodada.motivo];
    // Título igual ao código é texto técnico: cai no catálogo ou no texto genérico.
    if (info && info.titulo !== rodada.motivo) return info;
    const guia = catalogo[`${rodada.robo}.${rodada.motivo}`] ?? catalogo[rodada.motivo];
    if (guia && guia.titulo !== rodada.motivo) {
      return {
        titulo: guia.titulo,
        explicacao: guia.o_que_aconteceu,
        acao: guia.como_corrigir,
      };
    }
    if (info) return { ...info, titulo: 'Falha registrada pelo robô' };
    return {
      titulo: 'Motivo ainda não catalogado',
      explicacao: 'O robô registrou uma falha ainda sem explicação simples cadastrada.',
      acao: 'Consulte os prints da rodada e as falhas de 30 dias.',
    };
  }
  if (rodada.resultado !== 'ok') {
    return {
      titulo: rodada.resultado === 'parcial' ? 'A rodada terminou com ressalva.' : 'A rodada falhou.',
      explicacao: 'O robô não registrou o motivo.',
      acao: 'Consulte os prints da rodada e as falhas de 30 dias.',
    };
  }
  return null;
}

const temMatchMedia = () => typeof window.matchMedia === 'function';

export function useMidia(consulta: string): boolean {
  return useSyncExternalStore(
    (avisar) => {
      if (!temMatchMedia()) return () => undefined;
      const lista = window.matchMedia(consulta);
      lista.addEventListener('change', avisar);
      return () => lista.removeEventListener('change', avisar);
    },
    () => temMatchMedia() && window.matchMedia(consulta).matches,
  );
}

const SELETOR_FOCAVEL = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

/** Garante foco inicial dentro do <dialog>, armadilha de Tab e fechamento por Esc (inclusive no jsdom). */
export function useFocoDialogo(
  conteudoRef: RefObject<HTMLElement | null>,
  onClose: () => void,
  bloqueado = false,
) {
  const onCloseRef = useRef(onClose);
  const bloqueadoRef = useRef(bloqueado);
  useEffect(() => {
    onCloseRef.current = onClose;
    bloqueadoRef.current = bloqueado;
  });

  useEffect(() => {
    const dialog = conteudoRef.current?.closest('dialog');
    if (!dialog) return;

    let cancelado = false;
    queueMicrotask(() => {
      if (cancelado || !dialog.isConnected) return;
      if (!dialog.contains(document.activeElement)) {
        const primeiro =
          dialog.querySelector<HTMLElement>(`.crm-dialog-body ${SELETOR_FOCAVEL}`) ??
          dialog.querySelector<HTMLElement>(SELETOR_FOCAVEL);
        primeiro?.focus();
      }
    });

    const ehDialogoDoTopo = () => {
      const abertos = Array.from(document.querySelectorAll('dialog[open]'));
      return abertos.length === 0 || abertos[abertos.length - 1] === dialog;
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (!ehDialogoDoTopo()) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        if (!bloqueadoRef.current) onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const focaveis = Array.from(dialog.querySelectorAll<HTMLElement>(SELETOR_FOCAVEL));
      if (focaveis.length === 0) {
        event.preventDefault();
        return;
      }
      const primeiro = focaveis[0]!;
      const ultimo = focaveis[focaveis.length - 1]!;
      const ativo = document.activeElement;
      if (event.shiftKey) {
        if (ativo === primeiro || !dialog.contains(ativo)) {
          event.preventDefault();
          ultimo.focus();
        }
      } else if (ativo === ultimo || !dialog.contains(ativo)) {
        event.preventDefault();
        primeiro.focus();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => {
      cancelado = true;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [conteudoRef]);
}

/** A partir de seis seguradoras, a grade mantém os cartões legíveis abaixo da cena. */
export function disposicaoEstudio(n: number): { largura: number; sobreCena: boolean } {
  return { largura: 0.92 / Math.max(4, n), sobreCena: n <= 5 };
}
