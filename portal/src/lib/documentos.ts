// Upload de documentos do cadastro (spec 017g). O arquivo fica só na memória da página até o envio.
import { API_PUBLICA, ErroPublico } from "./publico";

export const MAX_BYTES = 10 * 1024 * 1024;
export const EXTENSOES = ["pdf", "jpg", "jpeg", "png"] as const;
export const ACEITA = ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png";

export function extensaoDe(nome: string): string {
  const ponto = nome.lastIndexOf(".");
  return ponto < 0 ? "" : nome.slice(ponto + 1).toLowerCase();
}

/** Conferência antes de enviar (o servidor confere de novo pelo conteúdo). null = ok. */
export function conferirArquivo(arquivo: { name: string; size: number }): string | null {
  if (!(EXTENSOES as readonly string[]).includes(extensaoDe(arquivo.name))) return "Tipo de arquivo não aceito. Envie PDF, JPG ou PNG.";
  if (arquivo.size === 0) return "O arquivo está vazio.";
  if (arquivo.size > MAX_BYTES) return "O arquivo passa de 10 MB. Envie uma versão menor (por exemplo, digitalizada em menor resolução).";
  return null;
}

/** "230 KB" / "1,4 MB": tamanho legível do arquivo escolhido. */
export function formatarTamanho(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1).replace(".", ",")} MB`;
}

export function mensagemDoEnvio(erro: unknown): string {
  if (erro instanceof ErroPublico) {
    if (erro.status === 408) return "O envio demorou demais. Tente novamente.";
    if (erro.status === 413) return "O arquivo passa de 10 MB. Envie uma versão menor.";
    if (erro.campo === "arquivo" || erro.campo === "extensao") return "O conteúdo não é um PDF, JPG ou PNG válido, ou não combina com a extensão do nome. Exporte de novo e tente outra vez.";
    if (erro.campo === "duplicado") return "Este mesmo arquivo já foi recebido neste documento. Não precisa enviar de novo.";
    if (erro.campo === "cota") return "O limite de arquivos ou de tamanho total foi atingido. Se precisar enviar outro documento, fale com a equipe da Schmid.";
    if (erro.campo === "tipo") return "Este documento não é pedido pelas seguradoras do seu cadastro.";
    if (erro.campo === "socio") return "Este documento não vale para este sócio (a habilitação SUSEP é só de sócio com SUSEP ou do responsável técnico).";
    if (erro.campo === "token") return "O link do cadastro não vale mais. Fale com a equipe da Schmid.";
    if (erro.status === 403) return "A verificação de segurança falhou. Faça a verificação de novo e tente outra vez.";
    if (erro.status === 429) return "Muitas tentativas seguidas. Aguarde um minuto e tente de novo.";
    if (erro.foraDoAr) return "O envio está fora do ar agora. Tente de novo em instantes.";
  }
  return "Não foi possível enviar o arquivo. Tente de novo.";
}

/** POST do arquivo bruto com progresso (0–100); devolve o id do documento recebido. Token do pedido em cabeçalho, nunca na URL. */
export function enviarDocumento(
  token: string, tipo: string, arquivo: File, turnstile: string, progresso: (pct: number) => void,
  socio?: number,
): Promise<string> {
  return new Promise((ok, falha) => {
    const xhr = new XMLHttpRequest();
    const query = new URLSearchParams({ tipo, extensao: extensaoDe(arquivo.name) });
    if (socio) query.set("socio", String(socio)); // spec 026: documento do sócio pela ordem (1..10)
    xhr.open("POST", `${API_PUBLICA}/publico/documentos?${query}`);
    xhr.withCredentials = false;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("X-Completar-Token", token);
    xhr.setRequestHeader("X-Turnstile-Token", turnstile);
    xhr.upload.onprogress = e => { if (e.lengthComputable) progresso(Math.round((e.loaded / e.total) * 100)); };
    xhr.onerror = () => falha(new ErroPublico(0));
    xhr.onload = () => {
      if (xhr.status === 201) {
        // 201 sem id utilizável: o servidor pode ter gravado, então o chamador confere a lista
        try {
          const id = (JSON.parse(xhr.responseText) as { id?: unknown }).id;
          return typeof id === "string" && id ? ok(id) : falha(new ErroPublico(0));
        } catch { return falha(new ErroPublico(0)); }
      }
      let campo: string | null = null;
      try {
        const corpo = JSON.parse(xhr.responseText) as { detail?: { campo?: unknown } };
        campo = typeof corpo?.detail?.campo === "string" ? corpo.detail.campo : null;
      } catch { /* corpo não JSON */ }
      falha(new ErroPublico(xhr.status, campo));
    };
    xhr.send(arquivo);
  });
}

export const AVISO_TALVEZ_RECEBIDO = "Pode ter sido recebido; confira a lista antes de reenviar.";

export type DocumentoRecebido = { id: string; tipo: string; tamanho: number };

/** Documentos que o servidor já gravou neste pedido (conferência depois de falha de rede). */
export async function listarDocumentos(token: string): Promise<DocumentoRecebido[]> {
  let resposta: Response;
  try {
    resposta = await fetch(`${API_PUBLICA}/publico/documentos`, {
      headers: { "X-Completar-Token": token },
      credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer",
    });
  } catch {
    throw new ErroPublico(0);
  }
  if (!resposta.ok) throw new ErroPublico(resposta.status);
  const corpo = await resposta.json().catch(() => null) as unknown;
  if (!Array.isArray(corpo)) throw new ErroPublico(0);
  return corpo.filter((d): d is DocumentoRecebido => typeof d?.id === "string" && typeof d?.tipo === "string" && typeof d?.tamanho === "number");
}

export function mensagemDaRemocao(erro: unknown): string {
  if (erro instanceof ErroPublico) {
    if (erro.campo === "pedido_fechado") return "O pedido já foi enviado à seguradora e não aceita mais remoção. Fale com a equipe da Schmid.";
    if (erro.campo === "remocao_indisponivel") return "Este documento não pode ser removido agora. Fale com a equipe da Schmid.";
    if (erro.campo === "documento") return "Este arquivo já não está no cadastro. Atualize a página.";
    if (erro.campo === "token") return "O link do cadastro não vale mais. Fale com a equipe da Schmid.";
    if (erro.status === 403) return "A verificação de segurança falhou. Faça a verificação de novo e tente outra vez.";
    if (erro.status === 429) return "Muitas tentativas seguidas. Aguarde um minuto e tente de novo.";
    if (erro.foraDoAr) return "O serviço está fora do ar agora. Tente de novo em instantes.";
  }
  return "Não foi possível remover o arquivo. Tente de novo.";
}

/** DELETE de um documento já recebido (mesmo token e Turnstile do envio). */
export async function removerDocumento(token: string, id: string, turnstile: string): Promise<void> {
  let resposta: Response;
  try {
    resposta = await fetch(`${API_PUBLICA}/publico/documentos/${encodeURIComponent(id)}`, {
      method: "DELETE",
      headers: { "X-Completar-Token": token, "X-Turnstile-Token": turnstile },
      credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer",
    });
  } catch {
    throw new ErroPublico(0);
  }
  if (resposta.status === 204) return;
  let campo: string | null = null;
  if (resposta.status === 422) {
    const corpo = await resposta.json().catch(() => null) as { detail?: { campo?: unknown } } | null;
    campo = typeof corpo?.detail?.campo === "string" ? corpo.detail.campo : null;
  }
  throw new ErroPublico(resposta.status, campo);
}
