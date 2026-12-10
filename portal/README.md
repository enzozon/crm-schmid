# Schmid Assessoria de Seguros

Site institucional da Schmid Assessoria de Seguros, em Vitória (ES), construído com Next.js App Router. A versão atual apresenta a empresa, reúne seguradoras e ramos de seguro em um diretório pesquisável e oferece caminhos de contato para clientes e corretores.

## Reformulação de 12/2026 (issue #111)

- Visual corporativo: fundo claro, tinta grafite, amarelo do monograma só em blocos sólidos, Archivo nos títulos e Public Sans no texto. Detalhes em `DESIGN.md` e `PRODUCT.md`.
- Home em ordem de conversão: hero, logos das seguradoras, 3 passos, benefícios, equipe, perguntas frequentes e chamada final.
- Conversão principal **Quero ser parceira** em `/cadastro`; secundária **Preciso de um seguro** em `/contato`.
- `/seja-parceiro` virou `/cadastro` (noindex, 301 em `public/_redirects`). `/contato?perfil=nova-parceria` é levado a `/cadastro` no navegador, porque o `_redirects` do Cloudflare Pages não casa query string.
- Sem `motion`, sem cookies, sem Google Analytics e sem Meta Pixel. Fotos em WebP.
- Lacunas de conteúdo aparecem como `[PREENCHER: ...]` e precisam de resposta da Schmid antes da publicação.

## Páginas e navegação

| Rota | Conteúdo |
| --- | --- |
| `/` | Proposta para corretoras, seguradoras parceiras, passos da parceria, benefícios, equipe, perguntas e chamada final. |
| `/corretores` | O que a parceria inclui, passos, guias para corretoras (`#guias`) e e-mails da equipe. |
| `/cadastro` | Cadastro de corretora parceira em etapas, com validação no navegador. Não indexado. |
| `/seguradoras` | Diretório interativo de seguradoras, ramos e orientações de cotação. |
| `/sobre` | Como a Schmid atua, fundador, equipe comercial e galeria. |
| `/assessoria-de-seguros-vitoria-es` | Página local: o que a assessoria faz, seguradoras, cadastro, região atendida e FAQ. Linkada pela home e pelo rodapé. |
| `/contato` | Formulário para clientes e corretores e canais de atendimento. |
| `/privacidade` | Texto provisório sobre dados, cookies e rastreamento. Não indexado. |

SEO: domínio canônico `https://tschmid.com.br` (`site.url`, usado em `metadataBase`, canonical, Open Graph, `sitemap.xml` e `robots.txt`); `www.tschmid.com.br` e `hero.tschmid.com.br` redirecionam com 301 para ele (regra no painel da Cloudflare, fora do código). Título e descrição por página, um H1 por página, Open Graph (`public/og.jpg`), JSON-LD `InsuranceAgency` no layout (endereço, `areaServed` Vitória/Espírito Santo/Brasil e telefones da equipe comercial em `contactPoint`) e `FAQPage` na home e na página de Vitória.

## Como funciona o diretório de seguradoras

A busca aceita nome da seguradora ou nome de um ramo e ignora acentos e diferença entre maiúsculas e minúsculas. Os filtros disponíveis são **Todos**, **Veículos**, **Residencial e condomínio**, **Empresas e RC**, **Vida e odonto**, **Garantia e fiança** e **Riscos especializados**. Busca e filtro podem ser combinados. O diretório mostra a contagem de resultados e oferece um botão para limpar os filtros quando a pesquisa não encontra empresas.

Ao abrir uma seguradora, o visitante encontra duas abas. **Ramos e exemplos** apresenta os produtos cadastrados e um exemplo explicativo. **Para pedir cotação** lista informações úteis para a primeira conversa. O perfil oferece acesso ao formulário da Schmid com a seguradora selecionada e a uma fonte oficial. Antes de abrir um link externo, o site exibe uma confirmação.

Os 14 perfis cadastrados incluem Zurich, Sompo, Pottencial, Excelsior, AXA, Ezze, MetLife, Suhai, Mapfre, Bradesco Seguros, Darwin, Swiss Re, Justos e Youse. A página inicial mostra as 14 marcas em uma grade estática. Seus arquivos de imagem e a lista `featuredPartners` ficam em `src/data/partners.ts`. Ao alterar as parcerias, mantenha esse arquivo, o diretório e as orientações de produtos consistentes.

Nos perfis de veículos, a Mapfre possui orientações para carros, motos e caminhões. A Zurich possui orientações para carros e motos, com caminhões sob consulta sobre enquadramento em frotas. A Justos possui orientações para carros particulares elegíveis e algumas picapes leves. As observações completas ficam em `vehicleNote`, no arquivo `src/data/insurer-guides.ts`.

Os exemplos são orientativos. Coberturas, franquias, aceitação e contratação dependem da proposta e das condições do seguro escolhido.

## Contato e parceria

O formulário em `/contato` prepara um e-mail no aplicativo do visitante: parceria e cadastro vão para `cadastro@tschmid.com.br`, os demais para `cotacao@tschmid.com.br`.

O cadastro em `/cadastro` é uma prévia: pede dados da corretora, perfil e seguradoras, documentos em PDF e consentimento, valida tudo no navegador (erros na hora, resumo no envio, progresso por etapa) e **não envia nada**. A integração com a API fica para outra fase.

## Base de conhecimento

A seção inicial em `/corretores` reúne orientações para preparar uma cotação, consultar seguradoras e iniciar uma parceria. Os guias ficam em `/corretores#guias`, com atalho "Guias" na navegação do celular. O conteúdo público fica em `src/data/broker-knowledge.ts`. O documento [`docs/base-de-conhecimento.md`](docs/base-de-conhecimento.md) descreve como organizar artigos para corretores e procedimentos internos da Schmid, incluindo fonte, responsável e revisão. Conteúdo interno depende de uma área com acesso próprio antes de ser disponibilizado à equipe.

## Executar localmente

Requisitos: **Node.js 24** (`.nvmrc`) e **pnpm** (versão no campo `packageManager`).

```sh
pnpm install
pnpm dev
```

| Comando | Descrição |
| --- | --- |
| `pnpm dev` | Servidor de desenvolvimento. |
| `pnpm lint` | ESLint. |
| `pnpm typecheck` | `tsc --noEmit`. |
| `pnpm build` | Export estático em `out/` (`output: "export"`). |

O CI (job `portal` em `.github/workflows/ci.yml`) roda install, lint, typecheck e build.

## Publicação no Cloudflare Pages

- Diretório raiz: `portal`. Comando de build: `pnpm build`. Pasta de saída: `out`.
- `public/_redirects` vira `out/_redirects` e traz os 301 de `/seja-parceiro` e `/clientes`.
- O texto de `/privacidade` ainda é provisório e pede revisão jurídica antes da publicação.

## Estrutura do projeto

```text
src/
  app/                  páginas, layout, estilos e metadados
  components/
    content/             seções, galeria e diretório de seguradoras
    forms/               formulários de contato e parceria
    layout/              cabeçalho, rodapé e marca
    ui/                  controles de interface
  data/
    insurers.ts          empresas, ramos, produtos e links
    insurer-guides.ts    filtros, exemplos e preparação para cotação
    partners.ts          imagens e lista das 14 marcas
    broker-knowledge.ts  três guias públicos para corretores
    site.ts              dados institucionais, navegação e CTA
    team.ts              fundador e equipe comercial
    partnership.ts       passos, benefícios, documentos e perguntas da parceria
public/
  about/                 fotos institucionais (WebP)
  _redirects             redirecionamentos do Cloudflare Pages
  og.jpg                 imagem de compartilhamento
  partners/              logos das marcas
  schmid-monograma.png   imagem da marca usada no layout
```

Para atualizar um ramo ou link externo, edite o perfil correspondente em `src/data/insurers.ts`. Para alterar filtros, exemplos ou orientações, edite `src/data/insurer-guides.ts`. Dados de contato e navegação estão em `src/data/site.ts`.
