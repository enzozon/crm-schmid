# Schmid Assessoria de Seguros

Site institucional da Schmid Assessoria de Seguros, em Vitória (ES), construído com Next.js App Router. A versão atual apresenta a empresa, reúne seguradoras e ramos de seguro em um diretório pesquisável e oferece caminhos de contato para clientes e corretores.

## Atualizações de 27/11/2026

- Navegação superior com todos os destinos visíveis em computadores e celulares, incluindo o menu **Conhecimento** com links diretos para os guias.
- Base de conhecimento inicial na página de corretores, com três guias abertos para leitura sobre cotação, consulta de seguradoras e início de parceria.
- Página **Sobre nós** com fotos e descrições de Hevelyn Valério, Elder Cavassani e Lucas Lyrio, além da apresentação de Thiago e sua nova foto.
- Texto institucional sobre parceiros comerciais com várias seguradoras citadas.
- Nome Mapfre padronizado e orientações nos perfis de veículos para Mapfre, Zurich e Justos.
- Mesmas três opções de atendimento na página inicial e no contato, com encaminhamento de cadastro e parceria para `cadastro@tschmid.com.br`.
- Sura retirada do diretório, das orientações e do banner de parceiros.
- Banner rotativo da página inicial com todas as 14 seguradoras atualmente cadastradas.

## O que foi atualizado em 26/11/2026

O commit `c7be216` atualizou o site público e os links de seguradoras. As mudanças no código incluem:

- Nova página **Seguradoras** em `/seguradoras`, com busca, filtros por tipo de seguro e perfis de empresas.
- Redirecionamento permanente de `/clientes` para `/seguradoras`.
- Perfis com ramos e produtos, exemplo de cobertura, orientações para preparar uma cotação e links para fontes oficiais.
- Formulário de contato com perfil de cliente ou corretor, seleção de assunto e identificação da seguradora escolhida no diretório.
- Atualizações de conteúdo institucional, marca, imagens e links das seguradoras parceiras.

O conteúdo exibido no diretório vem de `src/data/insurers.ts`, `src/data/insurer-guides.ts` e `src/data/partners.ts`. A presença de uma marca no site representa o conteúdo cadastrado nesses arquivos. Produtos e links devem ser conferidos com cada seguradora antes de uso comercial.

## Páginas e navegação

| Rota | Conteúdo |
| --- | --- |
| `/` | Apresentação da Schmid, soluções, marcas em destaque e chamadas para contato. |
| `/seguradoras` | Diretório interativo de seguradoras, ramos e orientações de cotação. |
| `/corretores` | Informações para corretores parceiros, orientações iniciais da base de conhecimento e acesso ao contato. |
| `/sobre` | Apresentação institucional e galeria de fotos. |
| `/contato` | Canais de atendimento e formulário para clientes e corretores. |
| `/privacidade` | Texto provisório sobre o uso dos dados no site demonstrativo. |
| `/clientes` | Redirecionamento permanente para `/seguradoras`. |

O layout compartilhado em `src/app/layout.tsx` inclui navegação, rodapé, metadados e link para pular ao conteúdo. As páginas usam componentes de `src/components/` e conteúdo de `src/data/`.

## Como funciona o diretório de seguradoras

A busca aceita nome da seguradora ou nome de um ramo e ignora acentos e diferença entre maiúsculas e minúsculas. Os filtros disponíveis são **Todos**, **Veículos**, **Residencial e condomínio**, **Empresas e RC**, **Vida e odonto**, **Garantia e fiança** e **Riscos especializados**. Busca e filtro podem ser combinados. O diretório mostra a contagem de resultados e oferece um botão para limpar os filtros quando a pesquisa não encontra empresas.

Ao abrir uma seguradora, o visitante encontra duas abas. **Ramos e exemplos** apresenta os produtos cadastrados e um exemplo explicativo. **Para pedir cotação** lista informações úteis para a primeira conversa. O perfil oferece acesso ao formulário da Schmid com a seguradora selecionada e a uma fonte oficial. Antes de abrir um link externo, o site exibe uma confirmação.

Os 14 perfis cadastrados incluem Zurich, Sompo, Pottencial, Excelsior, AXA, Ezze, MetLife, Suhai, Mapfre, Bradesco Seguros, Darwin, Swiss Re, Justos e Youse. O banner rotativo da página inicial exibe essas 14 marcas. Seus arquivos de imagem e a lista `featuredPartners` ficam em `src/data/partners.ts`. Ao alterar as parcerias, mantenha esse arquivo, o diretório e as orientações de produtos consistentes.

Nos perfis de veículos, a Mapfre possui orientações para carros, motos e caminhões. A Zurich possui orientações para carros e motos, com caminhões sob consulta sobre enquadramento em frotas. A Justos possui orientações para carros particulares elegíveis e algumas picapes leves. As observações completas ficam em `vehicleNote`, no arquivo `src/data/insurer-guides.ts`.

Os exemplos são orientativos. Coberturas, franquias, aceitação e contratação dependem da proposta e das condições do seguro escolhido.

## Contato e parceria

O formulário em `/contato` oferece **Quero atendimento sobre um seguro**, **Sou uma corretora parceira** e **Quero ser uma corretora parceira**. Os assuntos disponíveis mudam conforme a escolha. Os links internos podem abrir o formulário com `perfil` e `seguradora` preenchidos na URL. O formulário solicita nome, e-mail, telefone, assunto, mensagem e consentimento. O campo de corretora é opcional.

Após a validação, o navegador prepara um e-mail com os dados informados. Contatos de novas corretoras parceiras e assuntos de cadastro são direcionados a `cadastro@tschmid.com.br`. Os demais contatos usam `cotacao@tschmid.com.br`. O visitante precisa confirmar o envio no aplicativo de e-mail.

A página `/corretores` explica como iniciar uma parceria e direciona o visitante para o formulário único em `/contato`. O site não conclui cadastro, não envia a mensagem por servidor e não armazena os dados dos formulários.

## Base de conhecimento

A seção inicial em `/corretores` reúne orientações para preparar uma cotação, consultar seguradoras e iniciar uma parceria. Os guias aparecem abertos inicialmente e também podem ser acessados pelo menu Conhecimento, visível na navegação superior em computadores e celulares. O conteúdo público fica em `src/data/broker-knowledge.ts`. O documento [`docs/base-de-conhecimento.md`](docs/base-de-conhecimento.md) descreve como organizar artigos para corretores e procedimentos internos da Schmid, incluindo fonte, responsável e revisão. Conteúdo interno depende de uma área com acesso próprio antes de ser disponibilizado à equipe.

## Executar localmente

Requisitos: **Node.js 24** e **npm**. O arquivo `.nvmrc` seleciona a versão principal do Node. Use `npm ci` para instalar as versões registradas no `package-lock.json`.

```sh
npm ci
npm run dev
```

Abra `http://localhost:3000`. Se a porta 3000 estiver ocupada, escolha outra:

```sh
npm run dev -- --port 3100
```

O projeto usa Next.js 16, React 19, TypeScript e Tailwind CSS 4. A fonte Manrope é carregada por `next/font/google`, então a primeira compilação pode precisar de acesso ao Google Fonts. Não há variáveis de ambiente exigidas pelo código atual.

### Comandos disponíveis

| Comando | Finalidade |
| --- | --- |
| `npm run dev` | Inicia o servidor de desenvolvimento. |
| `npm run lint` | Executa o ESLint. |
| `npm run build` | Gera o build de produção. |
| `npm start` | Serve o build de produção. |

Se o Turbopack falhar no ambiente Windows, os comandos Next.js aceitam a opção `--webpack`:

```sh
npm run dev -- --webpack
npm run build -- --webpack
```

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
    partners.ts          imagens e lista das 14 marcas do banner
    broker-knowledge.ts  três guias públicos para corretores
    site.ts              dados institucionais e canais de contato
public/
  about/                 fotos institucionais
  partners/              logos das marcas
  schmid-monograma.png   imagem da marca usada no layout
```

Para atualizar um ramo ou link externo, edite o perfil correspondente em `src/data/insurers.ts`. Para alterar filtros, exemplos ou orientações, edite `src/data/insurer-guides.ts`. Dados de contato e navegação estão em `src/data/site.ts`.

## Validação

Execute:

```sh
npm run lint
npm run build
npm start
```

Depois, abra as rotas da tabela acima. Confira também a busca, os filtros, as duas abas dos perfis, os links externos, os parâmetros de contato e a preparação dos e-mails. O build de produção com `--webpack` foi concluído na validação local de 27/11/2026. As seis páginas principais responderam com HTTP 200 e `/clientes` redirecionou para `/seguradoras`.

## Publicação no Netlify

O projeto está na raiz do repositório. O `netlify.toml` define `npm run build` e publica `.next`. O `.nvmrc` seleciona Node.js 24.

1. Importe este repositório no Netlify e selecione a branch `main`.
2. Confirme o comando de build `npm run build` e a pasta de publicação `.next`.
3. Após a publicação, abra as páginas e teste os links e formulários no domínio gerado.

O texto de `/privacidade` ainda se identifica como provisório e pede revisão da Schmid e do responsável jurídico antes da publicação. O envio por e-mail depende de um aplicativo de e-mail configurado no dispositivo do visitante.
