# Spec 065 — cadastro assistido na Pottencial

- **Status:** implementada (envio bloqueado)
- **Tamanho (/maestro):** crítica (abre dado pessoal ao comercial)
- **Autor / data:** Lucas Favero — 2026-12-28

## Objetivo
O comercial clica em "Cadastrar na Pottencial" e o site abre preenchido com os dados do pedido. A pessoa
confere e avança cada passo.

## Regras de negócio
1. O botão aparece no par da Pottencial ainda aberto, para gestor, administrativo e comercial.
2. A ficha traz só o que o site pede: razão social, CNPJ, e-mail da corretora, nome, CPF e celular do
   sócio responsável.
3. A leitura exige o aceite da corretora com ciência da Pottencial.
4. O CRM só lê os dados depois que a extensão responde. Sem ela, nada é lido nem registrado.
5. O envio (o "Próximo" do passo 3) fica bloqueado na extensão. O status do par não muda.
6. O preenchimento roda no Chrome da pessoa, porque o reCAPTCHA do site barra navegador automatizado.

## Modelo de dados
Nenhuma tabela nova. Migração 0127: função `cadastro_ficha_pottencial(uuid)` e ação de auditoria
`abrir_pottencial`. Reversível; a descida apaga essa auditoria e pede confirmação.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | `/cadastros/pares/{id}/pottencial` | gestor, administrativo, comercial | — | `FichaPottencial` | 404; 409 `sem_aceite`, `sem_responsavel`, `cadastro_encerrado`, `divergencia_bloqueia`; 422 `campo` |

## Telas
- Pedido, cartão da Pottencial: botão e uma linha de aviso (aberta, extensão ausente ou o que corrigir).

## Permissões
- O comercial continua sem ler sócios, documentos e bancários no CRM, e sem ver pedido da equipe.
- A função é a única leitura nova, limitada ao par da Pottencial.

## Dados pessoais envolvidos
- Nome, CPF e celular do responsável, para preencher o cadastro que a corretora pediu.
- Cada leitura grava usuário, pedido e par em `auditoria_cadastro`. A resposta sai com `no-store`.
- No Chrome, a ficha fica só na memória da extensão e some ao fechar a aba.

## Critérios de aceite
- **Dado** um comercial e um pedido com aceite **quando** ele clica no botão **então** a Pottencial abre
  com o passo 1 preenchido e a auditoria tem um registro.
- **Dado** um par de outra seguradora **quando** a rota é chamada **então** responde 404 sem registrar.

## Fora do escopo
- Concluir o cadastro e mudar o status do par.
- Extensão: repositório `bot-pottencial-cadastro`. O ID dela está em `BotaoPottencial.tsx`.
