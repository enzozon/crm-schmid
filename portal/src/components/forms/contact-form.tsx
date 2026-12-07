"use client";

import { useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowUpRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { insurerProfiles } from "@/data/insurers";
import { Label } from "@/components/ui/label";
import { Checkbox } from "@/components/ui/checkbox";
import { mailto, site } from "@/data/site";

type Profile = "cliente" | "parceira";
const subjects: Record<Profile, string[]> = {
  cliente: ["Orientação sobre seguros", "Automóvel e frotas", "Vida em grupo", "Patrimonial", "Cyber", "Responsabilidade Civil", "Agronegócio", "Engenharia", "Transporte de cargas", "Garantia", "Aeronáutico", "Marítimo", "Outro assunto"],
  parceira: ["Cotação e segmentos", "Automóvel", "Cadastro, documentos e comissões", "Suporte operacional", "Outro assunto"],
};

export function ContactForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const requestedProfile = searchParams.get("perfil");
  const initialProfile: Profile = requestedProfile === "parceira" || requestedProfile === "corretor" ? "parceira" : "cliente";
  const [profile, setProfile] = useState<Profile>(initialProfile);
  const [subject, setSubject] = useState("");
  const selectedInsurer = profile === "cliente"
    ? insurerProfiles.find(item => item.brand === searchParams.get("seguradora"))
    : undefined;
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState("");
  const [prepared, setPrepared] = useState(false);

  function handleProfileChange(value: string) {
    if (value === "nova-parceria") {
      router.push("/seja-parceiro");
      return;
    }
    setProfile(value === "parceira" ? "parceira" : "cliente");
    setSubject("");
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (!consent) { setError("Confirme o consentimento para preparar a mensagem."); return; }
    const form = event.currentTarget;
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const name = String(data.get("nome") ?? "").trim();
    const email = String(data.get("email") ?? "").trim();
    const phone = String(data.get("telefone") ?? "").trim();
    const brokerage = String(data.get("corretora") ?? "").trim();
    const message = String(data.get("mensagem") ?? "").trim();
    if (!name || !email || !phone || !subject || !message) { setError("Preencha todos os campos obrigatórios."); return; }
    const destination = subject === "Cadastro, documentos e comissões" ? "cadastro@tschmid.com.br" : site.generalEmail;
    const brokerageLine = brokerage ? `\nCorretora: ${brokerage}` : "";
    const insurerLine = selectedInsurer ? `\nSeguradora de interesse: ${selectedInsurer.name}` : "";
    const profileLabel = profile === "cliente" ? "Atendimento sobre seguro" : "Corretora parceira";
    const body = `Nome: ${name}\nE-mail: ${email}\nTelefone: ${phone}${brokerageLine}\nPerfil: ${profileLabel}\nAssunto: ${subject}${insurerLine}\n\nMensagem:\n${message}\n\nConsentimento para uso dos dados neste contato: sim.`;
    setPrepared(true);
    window.location.href = mailto(destination, `Contato pelo site - ${subject}`, body);
  }

  return <form onSubmit={onSubmit} className="space-y-5" noValidate={false}>
    <div className="grid gap-5 sm:grid-cols-2"><div className="space-y-2"><Label htmlFor="contact-name">Nome *</Label><Input id="contact-name" name="nome" autoComplete="name" required minLength={2} placeholder="Seu nome" /></div><div className="space-y-2"><Label htmlFor="contact-email">E-mail *</Label><Input id="contact-email" name="email" type="email" autoComplete="email" required placeholder="voce@exemplo.com" /></div></div>
    <div className="grid gap-5 sm:grid-cols-2"><div className="space-y-2"><Label htmlFor="contact-phone">Telefone *</Label><Input id="contact-phone" name="telefone" type="tel" autoComplete="tel" required minLength={8} placeholder="(27) 99999-9999" /></div><div className="space-y-2"><Label htmlFor="contact-profile">Como deseja falar com a Schmid? *</Label><select id="contact-profile" name="perfil" value={profile} onChange={event => handleProfileChange(event.target.value)} className="h-12 w-full rounded-sm border border-[#d9dce0] bg-white px-4 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]"><option value="cliente">Quero atendimento sobre um seguro</option><option value="parceira">Sou uma corretora parceira</option><option value="nova-parceria">Quero ser uma corretora parceira</option></select></div></div>
    <div className="space-y-2">
      <Label htmlFor="contact-brokerage">Corretora</Label>
      <Input id="contact-brokerage" name="corretora" autoComplete="organization" placeholder="Nome da corretora, se houver" />
    </div>
    <div className="space-y-2"><Label htmlFor="contact-subject">Assunto *</Label><select id="contact-subject" name="assunto" value={subject} onChange={event => setSubject(event.target.value)} required className="h-12 w-full rounded-sm border border-[#d9dce0] bg-white px-4 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D8AF45]"><option value="">Selecione um assunto</option>{subjects[profile].map(item => <option key={item} value={item}>{item}</option>)}</select></div>
    {selectedInsurer && <p className="border-l-2 border-[#d8af45] bg-[#fbf7eb] px-4 py-3 text-sm">Seguradora de interesse <strong>{selectedInsurer.name}</strong></p>}
    <div className="space-y-2"><Label htmlFor="contact-message">Mensagem *</Label><Textarea id="contact-message" name="mensagem" required minLength={10} maxLength={3000} placeholder="Conte brevemente como podemos ajudar" /></div>
    <div className="flex items-start gap-3"><Checkbox id="contact-consent" checked={consent} onCheckedChange={value => setConsent(value === true)} aria-describedby="consent-description" /><div><Label htmlFor="contact-consent" className="cursor-pointer leading-6">Concordo com o uso dos meus dados para responder a este contato. *</Label><p id="consent-description" className="mt-1 text-xs leading-5 text-[#68727d]">A mensagem será aberta em seu aplicativo de e-mail. Consulte nossa <a href="/privacidade" className="underline underline-offset-2">política de privacidade</a>.</p></div></div>
    {error && <p role="alert" className="border-l-2 border-red-600 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</p>}
    {prepared && <p role="status" className="border-l-2 border-[#D8AF45] bg-[#fbf7eb] px-4 py-3 text-sm text-[#5b4a22]">Mensagem preparada. Confirme o envio no seu aplicativo de e-mail. Se ele não abriu, escreva para <a className="underline" href={`mailto:${site.generalEmail}`}>{site.generalEmail}</a>.</p>}
    <Button type="submit" size="lg" className="w-full sm:w-auto">Preparar e-mail <ArrowUpRight className="size-5" /></Button>
    <p className="text-xs leading-6 text-[#7c8590]">Este site de demonstração não envia nem armazena as informações do formulário.</p>
  </form>;
}
