# Spec 038 — Robô de cadastro da Youse

- **Status:** aprovada pelo Enzo em 2026-12-16, com as três decisões abaixo
- **Issue:** #355
- **Tamanho (/maestro):** crítica (integração externa, dados pessoais, migração)
- **Autor / data:** orquestrador — 2026-12-16

## Objetivo
Cadastrar corretoras no portal de parceiros da Youse com o mesmo fluxo dos outros robôs: o robô preenche, para na prévia e só envia depois da aprovação do gestor. As pendências da Youse passam a aparecer na tela `/robos`.

## Como o portal funciona
Levantado em 2026-12-16 no código público da página, sem preencher nem enviar nada.
1. `/corretoras/cadastro` (login da assessoria) tem **um formulário único**. O botão final chama `indicateBroker`, que **cria o cadastro**. Digitar o CNPJ só consulta a disponibilidade e não cria rascunho (confirmado pelo Enzo).
2. Depois de criado, `/corretoras/cadastro/<id>` recebe três documentos: Cartão CNPJ, Certificado SUSEP e Contrato social e/ou última alteração (PDF, JPG ou PNG).
3. A Youse analisa. O cadastro aparece na lista que a vistoria já lê (spec 030).

## Abordagens consideradas
- **A. Preencher a tela, na sessão já logada (escolhida):** aba própria no navegador da vistoria (spec 030). Mesmo padrão dos outros robôs e com prova em print.
- **B. Chamar o GraphQL direto:** mais rápido, mas exige manusear o token da conta e não mostra a tela preenchida. Recusada.
- **C. Continuar manual:** é o que existe hoje.

## De onde vem cada campo
| Campo da Youse | Fonte no pedido |
|---|---|
| CNPJ, código SUSEP, nome | `cnpj`, `susep`, `razao_social` |
| E-mail comercial | `email` |
| Endereço fiscal e endereço comercial | endereço do pedido (o mesmo nos dois) |
| Inscrição municipal | `inscricao_municipal` |
| Inscrição estadual (obrigatória) | não existe no pedido: "ISENTO" (decisão 1) |
| Perfil administrador: nome, e-mail, telefone | contato da corretora no pedido: `contato_nome`, `email`, `telefone` (decisão 2) |
| Responsável legal: nome, e-mail, telefone | sócio marcado como responsável |
| Banco, agência, conta e dígitos; operação quando o portal pedir | `pedido_dados_bancarios` |
| Relacionamento com funcionário do grupo (Youse, CNP) | pergunta nova no formulário (decisão 3) |

## Regras
1. **Preparar** preenche tudo, lê de volta da página, tira os prints e **para antes do botão que cadastra**. Uma trava de rede aborta qualquer `mutation` e qualquer envio de arquivo nessa etapa.
2. **Enviar** só com prévia aprovada pelo gestor, `envio_real_ativo` ligado e canário ok. A intenção é gravada antes de `indicateBroker` sair, uma única vez. Em seguida o robô anexa os três documentos e confere a tela final.
3. Cadastro criado e documento que falhou: situação própria, "Cadastrada, faltam documentos". O robô nunca cria de novo; a nova tentativa só anexa.
4. Resposta incerta: `envio_indeterminado`. O robô consulta a disponibilidade do CNPJ e a lista; nunca reenvia sozinho.
5. CNPJ já cadastrado, suspenso ou inexistente na SUSEP: para com o motivo na tela, sem prévia.
6. O robô marca e confere as caixas de aceite do site (`term` e `policy`), registrando na prévia (a corretora já deu a Ciência da Youse no pedido). Qualquer outro termo desconhecido continua parando em `termo_na_tela`. Captcha nunca é resolvido e envio real segue bloqueado até homologação.
7. Antes do preenchimento, o login segue a regra 4 da spec 043 e depende da confirmação do endpoint pela guarda de rede. Sem sessão durante o preenchimento ou o envio, o robô para com `sem_login` e avisa "Entre no portal da Youse".
8. **Canário** diário, como nos outros: abre a página, confere campos e sessão; não digita nem clica.
9. **Pendências:** os pares abertos da Youse entram na tela assim que o robô existir. O que tem dado faltando cai em "Falta dado", com a lista do que falta e o link para a corretora completar. Nenhum disparo é automático.

## Modelo de dados
Migração depois da 0062 (Zurich): inclui `youse` em `seguradora_tem_robo` e nas listas de batimentos, avisos e rodadas; documentos exigidos da Youse passam a ser só os três; campos novos conforme as decisões 1 e 3. Reversível.

## Contrato da API e telas
Nenhuma rota nova: o valor `youse` entra nas rotas de `/robos`. Ela aparece no Painel, no Estúdio 3D, no pipeline (spec 037) e na página do pedido.

## Dados pessoais
Mesmas regras dos outros robôs: logs só com id, situação, motivo e passo. Prints e anexos ficam na pasta privada e vencem no prazo atual. Testes só com dados fictícios e página simulada.

## Critérios de aceite
- Teste por regra, com página simulada; a trava de rede prova que o preparo não deixa sair `mutation` nem arquivo.
- Duas aprovações seguidas geram um único `indicateBroker`.
- Falha no segundo documento não recria o cadastro.
- Migração sobe, desce e sobe de novo.
- Um preparo real, sem envio, com pedido completo, conferido pelo Enzo na prévia.

## Decisões do Enzo (2026-12-16)
1. **Inscrição estadual:** "ISENTO" quando o pedido não tiver.
2. **Perfil administrador** (quem recebe o acesso ao portal): o contato da corretora no pedido.
3. **Relacionamento com funcionário da Youse ou da CNP:** pergunta nova no formulário, para todas as corretoras; com "sim", pede tipo de relacionamento, nome e área do funcionário. Nos pedidos já abertos, a equipe confirma na página do pedido. Sem resposta, o pedido fica em "Falta dado"; o robô nunca supõe "não".

## Fora do escopo
Transferência entre assessorias, cadastro de funcionários da corretora, envio real ligado.
