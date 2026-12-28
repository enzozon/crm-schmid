const FALHAS: Record<string, string> = {
  navegador_sem_login: 'o navegador do robô não está logado no portal da Suhai',
  captcha_no_portal: 'o portal pediu captcha',
  termo_no_portal: 'há um termo no portal que uma pessoa precisa ler e decidir',
  chrome_ocupado: 'o navegador estava ocupado com outro robô',
  formato_novo: 'o portal mudou e a coleta precisa de ajuste',
  tempo_esgotado: 'o portal demorou demais para responder',
  erro_portal: 'o portal respondeu com erro',
  teto_de_chamadas: 'a coleta passou do limite de consultas ao portal',
  lista_incompleta: 'a lista de corretoras veio incompleta',
  codigo_repetido: 'o portal repetiu uma corretora no painel',
  valor_ilegivel: 'o portal mostrou um valor que não deu para ler',
  status_desconhecido: 'o portal mostrou um status de proposta que o CRM não conhece',
  painel_nao_fecha: 'as somas do painel não bateram',
  portal_vazio: 'o painel veio vazio num mês que já tinha produção',
  pacote_invalido: 'o arquivo da coleta veio com erro',
};

/** Código desconhecido vira texto genérico: o código cru não vai para a tela. */
export const motivoFalha = (codigo: string | null) =>
  (codigo && Object.hasOwn(FALHAS, codigo) ? FALHAS[codigo] : 'a coleta não terminou');

/** Em mês fechado vale o número do fechamento; o que mudou depois é ajuste (spec 061, regra 21). */
export const queVale = <T,>(l: { atual: T; fechado: T | null }): T => l.fechado ?? l.atual;

export const comSinal = (texto: string, n: number) => (n > 0 ? `+${texto}` : texto);
