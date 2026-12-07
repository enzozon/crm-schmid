# Product

<!-- impeccable:product-schema 1 -->

> Registro escrito sem entrevista (execução delegada pelo orquestrador). Fonte: `docs/brief-reformulacao.md`, o README e o conteúdo atual do site. Itens marcados "(inferido)" precisam de confirmação da Schmid.

## Platform

web

## Users

1. **Dono ou gestor de corretora de seguros** que quer acesso a mais seguradoras, com apoio comercial e operacional. Chega pelo Instagram (celular, `utm_source=instagram`) ou pelo Google ("assessoria de seguros Vitória/ES"). Tarefa: entender rápido se vale ser parceira e iniciar o cadastro.
2. **Empresa ou pessoa que procura seguro** e chega pelo diretório de seguradoras. Tarefa: achar a seguradora ou o ramo e pedir orientação ou cotação.

## Product Purpose

Site institucional da Schmid Assessoria de Seguros (Vitória, ES). Apresenta a assessoria, o diretório de seguradoras parceiras, guias para corretores e caminhos de contato.

- Conversão principal: a corretora inicia o cadastro de parceria em `/cadastro`.
- Conversão secundária: contato ou pedido de cotação em `/contato`.

## Positioning

Assessoria regional que dá à corretora acesso a 14 seguradoras cadastradas no site, com atendimento comercial por carteira e por seguradora, feito por pessoas nomeadas (Hevelyn, Elder, Lucas) e coordenado pelo fundador, Thiago Schmid.

## Operating Context

- O cadastro de parceria pede dados da corretora, perfil (multicálculo, foco, produção, seguradoras de interesse, Simples/ISS), documentos em PDF e consentimento LGPD.
- Hoje o cadastro é uma prévia: valida no navegador e não envia nada. A integração com a API é de outra fase (F2b2).
- O contato prepara um e-mail no aplicativo do visitante (`cotacao@` ou `cadastro@tschmid.com.br`).
- Hospedagem: HTML estático (Next `output: "export"`) no Cloudflare Pages.

## Capabilities and Constraints

- Diretório de seguradoras com busca, filtros e perfis (`src/data/insurers.ts`, `src/data/insurer-guides.ts`).
- Três guias públicos para corretores (`src/data/broker-knowledge.ts`).
- Sem cookies, sem Google Analytics e sem Meta Pixel (decisão D5).
- `/cadastro` não é indexado.
- Nenhuma dependência nova sem motivo forte.

## Brand Commitments

- Nome: Schmid Assessoria de Seguros. Monograma "S" amarelo (`public/schmid-monograma.png`, #FCC400) sobre um "S" claro, feito para fundo escuro.
- Voz: português do Brasil, direto, sóbrio e confiável (inferido do brief: "corporativo, sóbrio e confiável").

## Evidence on Hand

- Logos de 14 seguradoras (`public/partners/`).
- Fotos reais da equipe e do escritório (`public/about/`).
- Textos da equipe comercial e do fundador em `/sobre`.
- Endereço: Avenida Jerônimo Monteiro, 1000, Centro, Vitória — ES.
- **Ausentes, não inventar:** depoimentos, número de corretoras parceiras (o "600" do site antigo está sem fonte), prazos de aprovação, custos, prêmios, perfis oficiais em redes sociais.

## Product Principles

1. Verdade antes de persuasão: toda afirmação tem fonte no repositório ou vira `[PREENCHER]`.
2. A corretora decide em uma tela: proposta, prova e ação visíveis sem rolar no celular.
3. Pessoas reais no lugar de ornamento: equipe e escritório provam proximidade.
4. Leve por padrão: páginas de conteúdo funcionam sem JavaScript pesado.

## Accessibility & Inclusion

WCAG 2.2 AA: contraste, foco visível, rótulos, navegação por teclado e alvos de pelo menos 24 px.
