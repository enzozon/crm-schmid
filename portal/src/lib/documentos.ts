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
    if (erro.campo === "cota") return "O limite de arquivos ou de tamanho total foi atingido. Se precisar enviar outro documento, fale com a equipe da Schmid.";
    if (erro.campo === "tipo") return "Este documento não é pedido pelas seguradoras do seu cadastro.";
    if (erro.campo === "token") return "O link do cadastro não vale mais. Fale com a equipe da Schmid.";
    if (erro.status === 403) return "A verificação de segurança falhou. Faça a verificação de novo e tente outra vez.";
    if (erro.status === 429) return "Muitas tentativas seguidas. Aguarde um minuto e tente de novo.";
    if (erro.foraDoAr) return "O envio está fora do ar agora. Tente de novo em instantes.";
  }
  return "Não foi possível enviar o arquivo. Tente de novo.";
}

/** POST do arquivo bruto com progresso (0–100). Token do pedido em cabeçalho, nunca na URL. */
export function enviarDocumento(
  token: string, tipo: string, arquivo: File, turnstile: string, progresso: (pct: number) => void,
): Promise<void> {
  return new Promise((ok, falha) => {
    const xhr = new XMLHttpRequest();
    const query = new URLSearchParams({ tipo, extensao: extensaoDe(arquivo.name) });
    xhr.open("POST", `${API_PUBLICA}/publico/documentos?${query}`);
    xhr.withCredentials = false;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("X-Completar-Token", token);
    xhr.setRequestHeader("X-Turnstile-Token", turnstile);
    xhr.upload.onprogress = e => { if (e.lengthComputable) progresso(Math.round((e.loaded / e.total) * 100)); };
    xhr.onerror = () => falha(new ErroPublico(0));
    xhr.onload = () => {
      if (xhr.status === 201) return ok();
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
