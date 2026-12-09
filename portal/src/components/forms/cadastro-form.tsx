"use client";

import { useEffect, useRef, useState, type FormEvent, type ReactNode, type RefObject } from "react";
import { AnimatePresence, LazyMotion, domAnimation, m } from "motion/react";
import { Check, Clock, Copy } from "lucide-react";
import { usarMovimento } from "@/components/fx/usar-movimento";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { type TurnstileHandle } from "@/components/forms/turnstile";
import { EnvioDocumentos } from "@/components/forms/envio-documentos";
import {
  autopreenchimentoPorCnpj,
  campoDoFormulario,
  cnpjValido,
  ehCampoEndereco,
  enderecoDaReceita,
  enderecoReceitaCompleto,
  formatarCep,
  garantirComprovanteBancario,
  ITENS_ACEITE,
  mensagemErroCep,
  prepararPedido,
  soDigitos,
  uniao,
  type CampoEndereco,
  type CampoExigivel,
  type Documento,
  type EnderecoNormalizado,
} from "@/lib/cadastro";
import { ErroPublico, publico, type CepSaida, type CnpjSaida, type SeguradoraPublica } from "@/lib/publico";
import {
  CAMPOS_TEXTO_INICIAL,
  ENDERECO_MANUAL_INICIAL,
  ETAPAS_CADASTRO,
  ErrorsContext,
  hintClass,
  messageFor,
  type CampoEnderecoSemCep,
  type CamposTextoEstado,
  type CampoTextoNome,
  type EnderecoManualEstado,
  type Errors,
  type EtapaNumero,
} from "./cadastro/comum";
import { Progresso } from "./cadastro/progresso";
import { EtapaCnpj } from "./cadastro/etapa-cnpj";
import { EtapaSeguradoras } from "./cadastro/etapa-seguradoras";
import { ENDERECO_MANUAL_CAMPOS, EtapaDados } from "./cadastro/etapa-dados";
import { EtapaDocumentos } from "./cadastro/etapa-documentos";
import { EtapaConsentimento } from "./cadastro/etapa-consentimento";

const CAMPOS_ENDERECO_BUSCA: readonly CampoExigivel[] = ["cep", "logradouro", "bairro", "cidade", "uf"];
const CURVA_SAIDA: [number, number, number, number] = [0.23, 1, 0.32, 1];

export const VOLTE_EM_INSTANTES =
  "O cadastro está fora do ar agora. Volte em instantes: o que você digitou continua nesta página.";

function mensagemDoErro(erro: unknown) {
  if (erro instanceof ErroPublico) {
    if (erro.foraDoAr) return VOLTE_EM_INSTANTES;
    if (erro.status === 403)
      return "A verificação de segurança falhou. Faça a verificação de novo e tente outra vez.";
    if (erro.status === 429) return "Muitas tentativas seguidas. Aguarde um minuto e tente de novo.";
  }
  return "Não foi possível concluir agora. Confira os campos e tente de novo.";
}

function etapaDoCampo(nome: string): EtapaNumero {
  if (nome === "cnpj") return 1;
  if (nome === "seguradoras") return 2;
  if (nome === "aceite" || nome.startsWith("aceite_") || nome.startsWith("ciencia_") || nome === "verificacao") {
    return 5;
  }
  return 3;
}

function PainelEtapa({
  etapa,
  transicoes,
  tituloRef,
  focarResumo,
  resumoRef,
  children,
}: {
  etapa: EtapaNumero;
  transicoes: number;
  tituloRef: RefObject<HTMLHeadingElement | null>;
  focarResumo: boolean;
  resumoRef: RefObject<HTMLDivElement | null>;
  children: ReactNode;
}) {
  useEffect(() => {
    if (transicoes === 0) return;
    if (focarResumo && resumoRef.current) {
      resumoRef.current.focus();
      return;
    }
    tituloRef.current?.focus();
  }, [etapa, transicoes, focarResumo, resumoRef, tituloRef]);

  return <>{children}</>;
}

/** Formulário real do cadastro em assistente de 5 etapas (spec 017f + redesign fase 1). */
export function CadastroForm() {
  const { reduzido } = usarMovimento();
  const form = useRef<HTMLFormElement>(null);
  const resumo = useRef<HTMLDivElement>(null);
  const tituloEtapa = useRef<HTMLHeadingElement>(null);
  const sucesso = useRef<HTMLHeadingElement>(null);
  const captchaCnpj = useRef<TurnstileHandle>(null);
  const captchaPedido = useRef<TurnstileHandle>(null);

  const [etapa, setEtapa] = useState<EtapaNumero>(1);
  const [maiorEtapa, setMaiorEtapa] = useState<EtapaNumero>(1);
  const [direcao, setDirecao] = useState<1 | -1>(1);
  const [transicoes, setTransicoes] = useState(0);
  const [focarResumoNaEntrada, setFocarResumoNaEntrada] = useState(false);
  const [anuncioEtapa, setAnuncioEtapa] = useState("");

  const [catalogo, setCatalogo] = useState<SeguradoraPublica[] | null>(null);
  const [erroCatalogo, setErroCatalogo] = useState(false);
  const [cnpj, setCnpj] = useState("");
  const [consulta, setConsulta] = useState<CnpjSaida | "buscando" | "erro" | null>(null);
  const [erroConsulta, setErroConsulta] = useState("");
  const [tokenCnpj, setTokenCnpj] = useState<string | null>(null);
  const [tokenPedido, setTokenPedido] = useState<string | null>(null);
  const [escolhidas, setEscolhidas] = useState<string[]>([]);

  const [camposTexto, setCamposTexto] = useState<CamposTextoEstado>(CAMPOS_TEXTO_INICIAL);
  const camposTextoRef = useRef<CamposTextoEstado>(CAMPOS_TEXTO_INICIAL);

  const [foco, setFoco] = useState<string[]>([]);
  const [multicalculo, setMulticalculo] = useState<string[]>([]);
  const [simples, setSimples] = useState<"sim" | "nao" | null>(null);
  const [iss, setIss] = useState("");
  const [pagamento, setPagamento] = useState<"conta" | "pix">("conta");

  const [enderecoReceita, setEnderecoReceita] = useState<EnderecoNormalizado | null>(null);
  const [cepDigitado, setCepDigitado] = useState("");
  const [cepStatus, setCepStatus] = useState<"ocioso" | "buscando" | "ok" | "erro">("ocioso");
  const [cepErro, setCepErro] = useState("");
  const [enderecoCep, setEnderecoCep] = useState<CepSaida | null>(null);
  const [modoManualEndereco, setModoManualEndereco] = useState(false);
  const [camposEnderecoLiberados, setCamposEnderecoLiberados] = useState<ReadonlySet<CampoEndereco>>(
    () => new Set(),
  );
  const [enderecoManualValores, setEnderecoManualValores] =
    useState<EnderecoManualEstado>(ENDERECO_MANUAL_INICIAL);

  const [aceites, setAceites] = useState<Record<string, boolean>>({});
  const geracaoCep = useRef(0);
  const ultimoCepConsultado = useRef("");
  const [errors, setErrors] = useState<Errors>({});
  const [aviso, setAviso] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [resultado, setResultado] = useState<{
    protocolo: string;
    link: string;
    token: string;
    documentos: Documento[];
  } | null>(null);

  const buscarCatalogo = () => publico.requisitos().then(setCatalogo, () => setErroCatalogo(true));
  function carregarCatalogo() {
    setErroCatalogo(false);
    buscarCatalogo();
  }
  useEffect(() => {
    buscarCatalogo();
  }, []);
  useEffect(() => {
    if (resultado) sucesso.current?.focus();
  }, [resultado]);

  // nada fica guardado no navegador: avisa antes de sair com o formulário preenchido
  const sujo = useRef(false);
  useEffect(() => {
    if (resultado) return;
    const avisar = (e: BeforeUnloadEvent) => {
      if (sujo.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", avisar);
    return () => window.removeEventListener("beforeunload", avisar);
  }, [resultado]);

  const escolhidasInfo = (catalogo ?? []).filter((s) => escolhidas.includes(s.seguradora));
  const { campos: exigidos, documentos } = uniao(catalogo ?? [], escolhidas);
  const documentosObrigatorios = garantirComprovanteBancario(documentos);
  const cnpjOk = cnpjValido(cnpj);
  const autopreenchimentoFalhou =
    consulta === "erro" ||
    (typeof consulta === "object" &&
      consulta !== null &&
      (consulta.receita === "falha" || consulta.susep === "falha"));
  const receitaAusente = typeof consulta === "object" && consulta?.receita === "ausente";
  const receitaCompleta = enderecoReceitaCompleto(enderecoReceita);
  const cepObrigatorio = CAMPOS_ENDERECO_BUSCA.some((c) => exigidos.has(c));

  // respostas e campos autopreenchidos valem só para o CNPJ digitado agora
  const auto = useRef(autopreenchimentoPorCnpj());
  function camposAutoAtuais() {
    return {
      razao_social: camposTextoRef.current.razao_social,
      susep: camposTextoRef.current.susep,
    };
  }
  function aplicarAuto(valores: Record<string, string> | null) {
    if (!valores || !Object.keys(valores).length) return;
    const proximo = { ...camposTextoRef.current };
    for (const [nome, valor] of Object.entries(valores)) {
      if (nome === "razao_social" || nome === "susep") {
        proximo[nome] = valor;
      }
    }
    camposTextoRef.current = proximo;
    setCamposTexto(proximo);
  }

  function atualizarTexto(nome: CampoTextoNome, valor: string) {
    sujo.current = true;
    const proximo = { ...camposTextoRef.current, [nome]: valor };
    camposTextoRef.current = proximo;
    setCamposTexto(proximo);
    if (errors[nome]) {
      setErrors((atual) => {
        const resto = { ...atual };
        delete resto[nome];
        return resto;
      });
    }
  }

  function atualizarEnderecoManual(nome: CampoEnderecoSemCep, valor: string) {
    sujo.current = true;
    setEnderecoManualValores((atual) => ({ ...atual, [nome]: valor }));
    if (errors[nome]) {
      setErrors((atual) => {
        const resto = { ...atual };
        delete resto[nome];
        return resto;
      });
    }
  }

  function digitouCnpj(valor: string) {
    sujo.current = true;
    setCnpj(valor);
    if (errors.cnpj) {
      setErrors((atual) => {
        const resto = { ...atual };
        delete resto.cnpj;
        return resto;
      });
    }
    if (soDigitos(valor) === soDigitos(cnpj)) return;
    if (consulta === "buscando") captchaCnpj.current?.reset();
    aplicarAuto(auto.current.digitou(valor, camposAutoAtuais()));
    if (enderecoReceita?.cep && soDigitos(cepDigitado) === soDigitos(enderecoReceita.cep)) {
      setCepDigitado("");
      ultimoCepConsultado.current = "";
    }
    setEnderecoReceita(null);
    setEnderecoManualValores(ENDERECO_MANUAL_INICIAL); // endereço digitado era da corretora anterior
    setCamposEnderecoLiberados(new Set());
    setConsulta(null);
    setErroConsulta("");
  }

  async function buscarCep(valor: string) {
    const digitos = soDigitos(valor);
    if (digitos.length !== 8) {
      setErrors((e) => ({ ...e, cep: "CEP inválido. Informe os 8 números." }));
      return;
    }
    setErrors((atual) => {
      if (!atual.cep) return atual;
      const resto = { ...atual };
      delete resto.cep;
      return resto;
    });
    ultimoCepConsultado.current = digitos;
    const minhaGeracao = ++geracaoCep.current;
    setCepStatus("buscando");
    setCepErro("");
    try {
      const r = await publico.cep(digitos);
      if (minhaGeracao !== geracaoCep.current) return;
      const cepLimpo = r.cep || digitos;
      setCepDigitado(formatarCep(cepLimpo));
      setEnderecoCep({
        cep: cepLimpo,
        logradouro: r.logradouro?.trim() || "",
        bairro: r.bairro?.trim() || "",
        cidade: r.cidade?.trim() || "",
        uf: (r.uf?.trim() || "").toUpperCase(),
      });
      setCepStatus("ok");
      // campos que vêm do CEP passam a valer pela nova busca; número e complemento ficam
      setEnderecoManualValores(({ numero, complemento }) => ({
        ...ENDERECO_MANUAL_INICIAL,
        numero,
        complemento,
      }));
      setModoManualEndereco(false);
      setCamposEnderecoLiberados(new Set());
    } catch (erro) {
      if (minhaGeracao !== geracaoCep.current) return;
      setEnderecoCep(null);
      setCepStatus("erro");
      setModoManualEndereco(true);
      setCepErro(mensagemErroCep(erro));
    }
  }

  function digitouCep(valor: string) {
    sujo.current = true;
    setCepDigitado(valor);
    setErrors((atual) => {
      if (!atual.cep) return atual;
      const resto = { ...atual };
      delete resto.cep;
      return resto;
    });
    const digitos = soDigitos(valor);
    if (digitos !== ultimoCepConsultado.current) {
      geracaoCep.current++;
      if (enderecoCep || cepStatus !== "ocioso") {
        setEnderecoCep(null);
        setCepStatus("ocioso");
        setCepErro("");
      }
      if (digitos.length === 8) void buscarCep(digitos);
    }
  }

  async function buscarCnpj() {
    if (!cnpjOk) {
      setErrors((e) => ({ ...e, cnpj: "CNPJ inválido. Confira os 14 números." }));
      return;
    }
    if (!tokenCnpj) {
      setErroConsulta("Faça a verificação de segurança ao lado do botão.");
      return;
    }
    setErrors((atual) => {
      const resto = { ...atual };
      delete resto.cnpj;
      return resto;
    });
    setErroConsulta("");
    setConsulta("buscando");
    const consultado = soDigitos(cnpj);
    const vigente = auto.current.iniciouConsulta();
    try {
      const r = await publico.cnpj(consultado, tokenCnpj);
      if (!vigente()) return;
      const valores = auto.current.respondeu(consultado, camposAutoAtuais(), {
        razao_social: r.razao_social,
        susep: r.susep_codigo,
      });
      if (valores === null) return; // o CNPJ digitado já é outro: resposta antiga não preenche nada
      aplicarAuto(valores);
      const endReceita = r.receita === "ok" ? enderecoDaReceita(r.endereco) : null;
      setCamposEnderecoLiberados(new Set());
      if (endReceita) {
        geracaoCep.current++;
        ultimoCepConsultado.current = "";
        setEnderecoReceita(endReceita);
        setEnderecoManualValores(ENDERECO_MANUAL_INICIAL);
        setEnderecoCep(null);
        setModoManualEndereco(false);
        setCepErro("");
        setCepStatus("ocioso");
        if (!enderecoReceitaCompleto(endReceita)) {
          setCepDigitado(endReceita.cep ? formatarCep(endReceita.cep) : "");
        }
      } else {
        setEnderecoReceita(null);
      }
      setConsulta(r);
    } catch (erro) {
      if (!vigente()) return;
      setEnderecoReceita(null);
      setCamposEnderecoLiberados(new Set());
      setConsulta("erro");
      setErroConsulta(
        erro instanceof ErroPublico && (erro.status === 403 || erro.status === 429)
          ? mensagemDoErro(erro)
          : "Não conseguimos buscar os dados agora. Preencha à mão: o cadastro segue normalmente.",
      );
    } finally {
      if (vigente()) captchaCnpj.current?.reset();
    }
  }

  function resolverValoresEndereco(): EnderecoNormalizado {
    if (receitaCompleta && enderecoReceita) {
      return {
        cep: camposEnderecoLiberados.has("cep")
          ? cepDigitado || formatarCep(enderecoReceita.cep)
          : enderecoReceita.cep,
        logradouro:
          enderecoReceita.logradouro && !camposEnderecoLiberados.has("logradouro")
            ? enderecoReceita.logradouro
            : enderecoManualValores.logradouro,
        numero:
          enderecoReceita.numero && !camposEnderecoLiberados.has("numero")
            ? enderecoReceita.numero
            : enderecoManualValores.numero,
        complemento:
          enderecoReceita.complemento && !camposEnderecoLiberados.has("complemento")
            ? enderecoReceita.complemento
            : enderecoManualValores.complemento,
        bairro:
          enderecoReceita.bairro && !camposEnderecoLiberados.has("bairro")
            ? enderecoReceita.bairro
            : enderecoManualValores.bairro,
        cidade:
          enderecoReceita.cidade && !camposEnderecoLiberados.has("cidade")
            ? enderecoReceita.cidade
            : enderecoManualValores.cidade,
        uf:
          enderecoReceita.uf && !camposEnderecoLiberados.has("uf")
            ? enderecoReceita.uf
            : enderecoManualValores.uf,
      };
    }

    if (enderecoCep && !modoManualEndereco) {
      const combinado: Omit<EnderecoNormalizado, "cep"> = {
        logradouro: enderecoCep.logradouro || enderecoReceita?.logradouro || "",
        numero: enderecoReceita?.numero || "",
        complemento: enderecoReceita?.complemento || "",
        bairro: enderecoCep.bairro || enderecoReceita?.bairro || "",
        cidade: enderecoCep.cidade || enderecoReceita?.cidade || "",
        uf: enderecoCep.uf || enderecoReceita?.uf || "",
      };
      return {
        cep: cepDigitado,
        logradouro:
          combinado.logradouro && !camposEnderecoLiberados.has("logradouro")
            ? combinado.logradouro
            : enderecoManualValores.logradouro,
        numero:
          combinado.numero && !camposEnderecoLiberados.has("numero")
            ? combinado.numero
            : enderecoManualValores.numero,
        complemento:
          combinado.complemento && !camposEnderecoLiberados.has("complemento")
            ? combinado.complemento
            : enderecoManualValores.complemento,
        bairro:
          combinado.bairro && !camposEnderecoLiberados.has("bairro")
            ? combinado.bairro
            : enderecoManualValores.bairro,
        cidade:
          combinado.cidade && !camposEnderecoLiberados.has("cidade")
            ? combinado.cidade
            : enderecoManualValores.cidade,
        uf:
          combinado.uf && !camposEnderecoLiberados.has("uf")
            ? combinado.uf
            : enderecoManualValores.uf,
      };
    }

    const campoParcial = (nome: CampoEnderecoSemCep) => {
      if (enderecoReceita?.[nome] && !camposEnderecoLiberados.has(nome)) {
        return enderecoReceita[nome];
      }
      if (modoManualEndereco || camposEnderecoLiberados.has(nome)) {
        return enderecoManualValores[nome];
      }
      return "";
    };

    return {
      cep: cepDigitado,
      logradouro: campoParcial("logradouro"),
      numero: campoParcial("numero"),
      complemento: campoParcial("complemento"),
      bairro: campoParcial("bairro"),
      cidade: campoParcial("cidade"),
      uf: campoParcial("uf"),
    };
  }

  function irParaEtapa(destino: EtapaNumero, opcoes?: { preservarErros?: boolean }) {
    if (destino === etapa) return;
    setDirecao(destino > etapa ? 1 : -1);
    setEtapa(destino);
    setMaiorEtapa((atual) => (destino > atual ? destino : atual));
    setTransicoes((n) => n + 1);
    setFocarResumoNaEntrada(Boolean(opcoes?.preservarErros));
    if (!opcoes?.preservarErros) {
      setErrors({});
      setAviso("");
    }
    const info = ETAPAS_CADASTRO[destino - 1];
    setAnuncioEtapa(`Etapa ${destino} de ${ETAPAS_CADASTRO.length}: ${info.titulo}`);
  }

  function validarEtapa1(): Errors {
    const found: Errors = {};
    if (!cnpjOk) found.cnpj = "CNPJ inválido. Confira os 14 números.";
    else if (receitaAusente) found.cnpj = "Este CNPJ não foi encontrado na Receita. Confira o número.";
    return found;
  }

  function validarEtapa2(): Errors {
    const found: Errors = {};
    if (!escolhidas.length) found.seguradoras = "Escolha pelo menos uma seguradora.";
    return found;
  }

  function validarEtapa3(root: HTMLFormElement | null): Errors {
    const found: Errors = {};
    if (root && typeof root.querySelectorAll === "function") {
      root.querySelectorAll<HTMLElement>("[data-required-choices]").forEach((grupo) => {
        const nome = grupo.dataset.requiredChoices!;
        if (!grupo.querySelector("input:checked")) found[nome] = "Selecione pelo menos uma opção.";
      });
      root.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input[name], select[name]").forEach((campo) => {
        if (campo.name === "cnpj" || campo.closest("[data-required-choices]")) return;
        if (!found[campo.name] && !campo.checkValidity()) found[campo.name] = messageFor(campo);
      });
    } else {
      // Fallback para ambiente de teste sem DOM completo (ex.: vitest)
      if (!camposTexto.razao_social.trim()) found.razao_social = "Preencha este campo.";
      if (exigidos.has("email") && !camposTexto.email.trim()) found.email = "Preencha este campo.";
      if (exigidos.has("contato_nome") && !camposTexto.contato_nome.trim()) found.contato_nome = "Preencha este campo.";
      if (exigidos.has("telefone") && !camposTexto.telefone.trim()) found.telefone = "Preencha este campo.";
      if (pagamento === "conta") {
        for (const k of ["banco_codigo", "agencia", "conta", "digito"] as const) {
          if (!camposTexto[k].trim()) found[k] = "Preencha este campo.";
        }
      } else {
        if (!camposTexto.pix_tipo.trim()) found.pix_tipo = "Escolha uma opção.";
        if (!camposTexto.pix_chave.trim()) found.pix_chave = "Preencha este campo.";
      }
    }
    if (!receitaCompleta && !enderecoCep && !modoManualEndereco && cepObrigatorio && !found.cep) {
      found.cep = cepDigitado.trim()
        ? "Busque o CEP para preencher o endereço."
        : "Informe o CEP para preencher o endereço.";
    }
    return found;
  }

  function validarEtapa5(root: HTMLFormElement | null): Errors {
    const found: Errors = { ...validarEtapa1(), ...validarEtapa2() };
    for (const item of ITENS_ACEITE) {
      const chave = `aceite_${item.codigo}`;
      if (!aceites[chave]) found[chave] = "Marque esta opção para continuar.";
    }
    for (const s of escolhidasInfo) {
      const chave = `ciencia_${s.seguradora}`;
      if (!aceites[chave]) found[chave] = "Marque esta opção para continuar.";
    }
    if (root && typeof root.querySelectorAll === "function") {
      root.querySelectorAll<HTMLInputElement>("input[name]").forEach((campo) => {
        if (campo.type === "hidden") return;
        if (!found[campo.name] && !campo.checkValidity()) found[campo.name] = messageFor(campo);
      });
    }
    if (!tokenPedido) found.verificacao = "Faça a verificação de segurança antes de enviar.";
    return found;
  }

  function avancarEtapa() {
    setAviso("");
    let found: Errors = {};
    if (etapa === 1) found = validarEtapa1();
    else if (etapa === 2) found = validarEtapa2();
    else if (etapa === 3) found = validarEtapa3(form.current);

    if (Object.keys(found).length > 0) {
      setErrors(found);
      if (typeof requestAnimationFrame === "function") {
        requestAnimationFrame(() => resumo.current?.focus());
      } else {
        resumo.current?.focus();
      }
      return;
    }

    if (etapa < 5) {
      irParaEtapa((etapa + 1) as EtapaNumero);
    }
  }

  function voltarEtapa() {
    if (etapa > 1) {
      irParaEtapa((etapa - 1) as EtapaNumero);
    }
  }

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (etapa < 5) {
      avancarEtapa();
      return;
    }
    const root = event.currentTarget;
    setAviso("");
    const found = validarEtapa5(root);
    setErrors(found);
    if (Object.keys(found).length) {
      if (typeof requestAnimationFrame === "function") {
        requestAnimationFrame(() => resumo.current?.focus());
      } else {
        resumo.current?.focus();
      }
      return;
    }
    setEnviando(true);
    try {
      const pedido = await prepararPedido(
        root,
        { cnpj, seguradoras: escolhidas, autopreenchimentoFalhou },
        escolhidasInfo,
      );
      const r = await publico.criarPedido(pedido, tokenPedido!);
      // D8: o link "completar" aparece só aqui; o token vai no fragmento (não chega ao servidor nem ao log)
      setResultado({
        protocolo: r.protocolo,
        link: `${window.location.origin}/cadastro/completar#${r.token}`,
        token: r.token,
        documentos: documentosObrigatorios,
      });
    } catch (erro) {
      if (erro instanceof ErroPublico && erro.status === 422 && erro.campo) {
        const nome = campoDoFormulario(erro.campo);
        const valoresEndereco = resolverValoresEndereco();
        if (ehCampoEndereco(nome)) {
          if (nome !== "cep") {
            const valorAtual = valoresEndereco[nome];
            setEnderecoManualValores((atual) => (atual[nome] ? atual : { ...atual, [nome]: valorAtual }));
          } else if (!cepDigitado && valoresEndereco.cep) {
            setCepDigitado(formatarCep(valoresEndereco.cep));
          }
          setCamposEnderecoLiberados((atual) => (atual.has(nome) ? atual : new Set([...atual, nome])));
        }
        setErrors({ [nome]: "Confira este campo." });
        const destino = etapaDoCampo(nome);
        if (destino !== etapa) {
          irParaEtapa(destino, { preservarErros: true });
        } else if (typeof requestAnimationFrame === "function") {
          requestAnimationFrame(() => resumo.current?.focus());
        } else {
          resumo.current?.focus();
        }
      } else {
        setAviso(mensagemDoErro(erro));
      }
    } finally {
      captchaPedido.current?.reset();
      setEnviando(false);
    }
  }

  if (resultado) return <CadastroEnviado {...resultado} titulo={sucesso} />;

  const nErros = Object.keys(errors).length;
  const exigido = (nome: CampoExigivel) => exigidos.has(nome);
  const valoresEndereco = etapa === 5 ? resolverValoresEndereco() : null;

  const conteudoEtapa = (
    <PainelEtapa
      etapa={etapa}
      transicoes={transicoes}
      tituloRef={tituloEtapa}
      focarResumo={focarResumoNaEntrada}
      resumoRef={resumo}
    >
      {etapa === 1 && (
        <EtapaCnpj
          tituloRef={tituloEtapa}
          cnpj={cnpj}
          consulta={consulta}
          erroConsulta={erroConsulta}
          enderecoReceita={enderecoReceita}
          errors={errors}
          captchaCnpj={captchaCnpj}
          aoDigitarCnpj={digitouCnpj}
          aoTokenCnpj={setTokenCnpj}
          aoBuscarCnpj={buscarCnpj}
          aoAvancar={avancarEtapa}
        />
      )}

      {etapa === 2 && (
        <EtapaSeguradoras
          tituloRef={tituloEtapa}
          catalogo={catalogo}
          erroCatalogo={erroCatalogo}
          mensagemForaDoAr={VOLTE_EM_INSTANTES}
          escolhidas={escolhidas}
          errors={errors}
          aoRecarregarCatalogo={carregarCatalogo}
          aoAlternarSeguradora={(codigo) => {
            sujo.current = true;
            setEscolhidas((atual) =>
              atual.includes(codigo) ? atual.filter((x) => x !== codigo) : [...atual, codigo],
            );
            if (errors.seguradoras) {
              setErrors((atual) => {
                const resto = { ...atual };
                delete resto.seguradoras;
                return resto;
              });
            }
          }}
          aoSelecionarLista={(lista) => {
            sujo.current = true;
            setEscolhidas(lista);
            if (errors.seguradoras) {
              setErrors((atual) => {
                const resto = { ...atual };
                delete resto.seguradoras;
                return resto;
              });
            }
          }}
          aoVoltar={voltarEtapa}
          aoAvancar={avancarEtapa}
        />
      )}

      {etapa === 3 && (
        <EtapaDados
          tituloRef={tituloEtapa}
          exigido={exigido}
          camposTexto={camposTexto}
          aoMudarTexto={atualizarTexto}
          enderecoReceita={enderecoReceita}
          cepDigitado={cepDigitado}
          cepStatus={cepStatus}
          cepErro={cepErro}
          cepObrigatorio={cepObrigatorio}
          enderecoCep={enderecoCep}
          modoManualEndereco={modoManualEndereco}
          camposEnderecoLiberados={camposEnderecoLiberados}
          enderecoManualValores={enderecoManualValores}
          aoDigitarCep={digitouCep}
          aoBuscarCep={buscarCep}
          aoMudarEnderecoManual={atualizarEnderecoManual}
          foco={foco}
          multicalculo={multicalculo}
          aoAlternarFoco={(valor, marcado) => {
            sujo.current = true;
            setFoco((atual) => (marcado ? [...atual, valor] : atual.filter((x) => x !== valor)));
          }}
          aoAlternarMulticalculo={(valor, marcado) => {
            sujo.current = true;
            setMulticalculo((atual) => (marcado ? [...atual, valor] : atual.filter((x) => x !== valor)));
          }}
          simples={simples}
          iss={iss}
          aoMudarSimples={(valor) => {
            sujo.current = true;
            setSimples(valor);
          }}
          aoMudarIss={(valor) => {
            sujo.current = true;
            setIss(valor);
          }}
          pagamento={pagamento}
          aoMudarPagamento={(valor) => {
            sujo.current = true;
            setPagamento(valor);
          }}
          aoVoltar={voltarEtapa}
          aoAvancar={avancarEtapa}
        />
      )}

      {etapa === 4 && (
        <EtapaDocumentos
          tituloRef={tituloEtapa}
          documentosObrigatorios={documentosObrigatorios}
          aoVoltar={voltarEtapa}
          aoAvancar={avancarEtapa}
        />
      )}

      {etapa === 5 && (
        <EtapaConsentimento
          tituloRef={tituloEtapa}
          cnpj={cnpj}
          razaoSocial={camposTexto.razao_social}
          escolhidasInfo={escolhidasInfo}
          aceites={aceites}
          aoAlternarAceite={(chave, marcado) => {
            sujo.current = true;
            setAceites((atual) => ({ ...atual, [chave]: marcado }));
            if (errors[chave]) {
              setErrors((atual) => {
                const resto = { ...atual };
                delete resto[chave];
                return resto;
              });
            }
          }}
          captchaPedido={captchaPedido}
          aoTokenPedido={setTokenPedido}
          enviando={enviando}
          aviso={aviso}
          aoVoltar={voltarEtapa}
        />
      )}
    </PainelEtapa>
  );

  return (
    <ErrorsContext.Provider value={errors}>
      <div className="mx-auto max-w-3xl space-y-6">
        {/* Aviso inicial de preparo (spec item 8) */}
        <div className="flex items-start gap-3 rounded-xs border border-linha bg-superficie px-4 py-3 text-sm leading-6 text-tinta-2">
          <Clock aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-dourado" />
          <p>
            <strong className="font-semibold text-tinta">Cerca de 3 minutos</strong> — tenha em mãos o cartão CNPJ e o comprovante bancário.
          </p>
        </div>

        {/* Anúncio acessível de mudança de etapa */}
        <p className="sr-only" role="status" aria-live="polite" aria-atomic="true">
          {anuncioEtapa}
        </p>

        <Progresso
          etapa={etapa}
          total={ETAPAS_CADASTRO.length}
          maiorEtapa={maiorEtapa}
          aoIrParaEtapa={(destino) => irParaEtapa(destino)}
        />

        <form
          ref={form}
          method="dialog"
          noValidate
          onSubmit={enviar}
          onInput={() => {
            sujo.current = true;
          }}
          className="space-y-6 rounded-xs border border-linha bg-superficie/70 p-5 shadow-[0_18px_44px_-30px_rgba(10,14,23,0.32)] sm:p-8"
        >
          <noscript>
            <p
              role="alert"
              className="rounded-xs border border-perigo/60 bg-perigo/10 px-4 py-3.5 text-[0.9375rem] leading-6 text-tinta"
            >
              Ative o JavaScript para enviar o cadastro.
            </p>
          </noscript>

          {nErros > 0 && (
            <div
              ref={resumo}
              tabIndex={-1}
              role="alert"
              className="scroll-mt-36 rounded-xs border border-perigo/60 bg-perigo/10 px-4 py-3.5 outline-none"
            >
              <p className="font-semibold text-perigo">
                {nErros === 1 ? "Falta corrigir 1 campo." : `Faltam corrigir ${nErros} campos.`}
              </p>
              <p className="mt-1 text-sm text-tinta-2">
                Cada um está marcado em vermelho, com a explicação logo abaixo.
              </p>
            </div>
          )}

          {/* Na etapa 5, espelha em inputs ocultos os dados das etapas anteriores para manter prepararPedido idêntico */}
          {etapa === 5 && valoresEndereco && (
            <div hidden aria-hidden="true">
              <input type="hidden" name="razao_social" value={camposTexto.razao_social} />
              <input type="hidden" name="susep" value={camposTexto.susep} />
              <input type="hidden" name="inscricao_municipal" value={camposTexto.inscricao_municipal} />
              <input type="hidden" name="contato_nome" value={camposTexto.contato_nome} />
              <input type="hidden" name="email" value={camposTexto.email} />
              <input type="hidden" name="telefone" value={camposTexto.telefone} />
              <input type="hidden" name="whatsapp" value={camposTexto.whatsapp} />
              <input type="hidden" name="producao_ano" value={camposTexto.producao_ano} />
              <input type="hidden" name="cep" value={valoresEndereco.cep} />
              {ENDERECO_MANUAL_CAMPOS.map((c) => (
                <input key={`submit-${c.name}`} type="hidden" name={c.name} value={valoresEndereco[c.name]} />
              ))}
              {foco.map((item) => (
                <input key={`submit-foco-${item}`} type="hidden" name="foco" value={item} />
              ))}
              {multicalculo.map((item) => (
                <input key={`submit-mc-${item}`} type="hidden" name="multicalculo" value={item} />
              ))}
              {simples !== null && <input type="hidden" name="simples" value={simples} />}
              {simples === "sim" && <input type="hidden" name="aliquota_iss" value={iss} />}
              <input type="hidden" name="pagamento" value={pagamento} />
              {pagamento === "conta" ? (
                <>
                  <input type="hidden" name="banco_codigo" value={camposTexto.banco_codigo} />
                  <input type="hidden" name="agencia" value={camposTexto.agencia} />
                  <input type="hidden" name="conta" value={camposTexto.conta} />
                  <input type="hidden" name="digito" value={camposTexto.digito} />
                </>
              ) : (
                <>
                  <input type="hidden" name="pix_tipo" value={camposTexto.pix_tipo} />
                  <input type="hidden" name="pix_chave" value={camposTexto.pix_chave} />
                </>
              )}
            </div>
          )}

          {reduzido ? (
            <div key={etapa} data-etapa-transicao="reduzido">
              {conteudoEtapa}
            </div>
          ) : (
            <LazyMotion features={domAnimation}>
            <AnimatePresence mode="wait" initial={false}>
              <m.div
                key={etapa}
                data-etapa-transicao="animado"
                initial={{ opacity: 0, x: direcao * 14 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: direcao * -10 }}
                transition={{ duration: 0.2, ease: CURVA_SAIDA }}
              >
                {conteudoEtapa}
              </m.div>
            </AnimatePresence>
            </LazyMotion>
          )}
        </form>
      </div>
    </ErrorsContext.Provider>
  );
}

function CadastroEnviado({
  protocolo,
  link,
  token,
  documentos,
  titulo,
}: {
  protocolo: string;
  link: string;
  token: string;
  documentos: Documento[];
  titulo: RefObject<HTMLHeadingElement | null>;
}) {
  const [copiado, setCopiado] = useState(false);
  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="rounded-xs border border-dourado/50 bg-superficie p-6 sm:p-8 space-y-4">
        <div className="flex items-center gap-3">
          <span
            aria-hidden="true"
            className="grid size-10 shrink-0 place-items-center rounded-xs bg-acao text-acao-tinta"
          >
            <Check className="size-5" strokeWidth={2.5} />
          </span>
          <h2 ref={titulo} tabIndex={-1} className="t-h2 text-tinta outline-none">
            Recebemos o seu cadastro
          </h2>
        </div>
        <p className="t-lead">
          Protocolo <strong className="font-mono tabular-nums text-tinta">{protocolo}</strong>. A equipe da Schmid confere os dados e entra em contato em até 1 dia útil.
        </p>

        <div className="space-y-3 rounded-xs border border-dourado/50 bg-fundo px-5 py-4">
          <p className="font-semibold text-tinta">Guarde este link: ele aparece só agora.</p>
          <p className={hintClass}>
            Com ele você adiciona outras seguradoras ao mesmo cadastro nos próximos 30 dias. Não compartilhe.
          </p>
          <Label htmlFor="link-completar">Link para completar o cadastro</Label>
          <Input
            id="link-completar"
            readOnly
            value={link}
            onFocus={(e) => e.currentTarget.select()}
            className="font-mono text-sm"
          />
          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                navigator.clipboard.writeText(link).then(
                  () => setCopiado(true),
                  () => setCopiado(false),
                )
              }
            >
              <Copy aria-hidden="true" className="size-4" />
              Copiar link
            </Button>
            <p role="status" className="text-sm text-tinta-2">
              {copiado ? "Link copiado." : ""}
            </p>
          </div>
        </div>
      </div>

      <div className="rounded-xs border border-linha bg-superficie/70 p-6 sm:p-8 space-y-4">
        <EnvioDocumentos token={token} documentos={documentos} />
        <p className={hintClass}>
          Você pode enviar os documentos depois pelo link que mandamos por e-mail. Se faltar algum arquivo, envie depois pelo mesmo link.
        </p>
      </div>
    </div>
  );
}
