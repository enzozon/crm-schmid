# Spec 021a — C1 · Modelo, contas e configuração

Rascunho crítico da #33 · Codex · 09/12/2026. Depende do PORTÃO 1 e da [spec 005](005-autenticacao.md). Executor CRM responde pelo banco e Claude pela tela.

## Entrega

1. Associar conta ao código comercial estável, único por tenant, preservando UUID e histórico. O código é opcional para gestores sem carteira. Recusar código duplicado e troca que reatribua histórico.
2. Vincular contas existentes e convidar ausentes pelo fluxo 005 (gestor cria pendente, token individual de uso único válido por 72h, reemissão invalida o anterior). Autenticar pela sessão CRM. Alteração de papel segue auditoria e revogação de sessões da 005.
3. Atribuir gestor no CRM inteiro a Thiago, Lucas, Hevelyn e Elder. Conceder editor de metas e ponto exclusivamente a Thiago, Enzo e suporte. Manter a concessão administrativa separada das configurações funcionais para impedir autoconcessão.
4. Na configuração de Metas/Ponto, editar participação e active_from, uso do acumulado, seguradoras referenciadas pelo ID do cadastro, carteira por comercial e datas de início. Carregar valores iniciais da [021](021-metas-e-ponto.md). Guardar vigência e autor e validar intervalos da mesma pessoa antes de salvar.

## Critério de pronto

- Com gestor comercial sem editor, o backend reconhece edição da própria meta, importação própria e consulta de equipe, e recusa alteração de outro titular e correção de ponto. Editor sem código administra metas e ponto e não importa vendas pessoais.
- Habilitar/desabilitar participante preserva a vigência anterior. Inativo não bate ponto. Editor não assina por outro usuário. Exercitar permissões de C1 agora e repetir nas rotas funcionais de C2/C3.
- RLS testada com crm_app, duas pessoas por inquilino e dois inquilinos, inclusive FK cruzada e consulta por ID. Migração sobe e desce em base fictícia. Aceite da fase libera os serviços de domínio.
