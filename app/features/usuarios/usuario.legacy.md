# Usuario

Origem (Delphi — abrigo-legacy):
- Unit: `fonte/untFrmLogin.pas` (tela de login), `fonte/Unt/Usuario/`
  (`untFrmManutencaoUsuario`, `untFrmManAlterarSenha`, `untFrmConsultaUsuario`)
- Query de autenticação original:
  `SELECT id_usuario, nome, perfil FROM usuario WHERE login = :Login AND senha = :Senha`
- Banco: tabela `usuario` — colunas confirmadas via `CREATE TABLE` do dump de
  produção `sgf_abrigo` (2026-09-09): `id_usuario` (int, PK), `nome`
  (varchar(60)), `login` (varchar(60)), `senha` (varchar(60)), `ativo`
  (varchar(3) 'Sim'/'Não'), `perfil` (varchar(20)).

## Achados de segurança do legado

1. **Senha em texto plano, sem nenhum hash** (`untFrmLogin.pas`,
   `ValidaUsuario`). A coluna `senha` guardava a senha literal.
2. **A query de login nunca checava `ativo`.** Um usuário desativado
   continuava entrando.

## O que mudou de propósito

O login próprio foi retirado em 21/12/2026: login, senha e perfil são do CAAF.

- O painel de usuários e a troca de senha obrigatória, de 03/12/2026, saíram
  junto. A coluna `trocar_senha` (migração 0033) ficou, sem uso.
- Todos os usuários são recriados no CAAF. Nenhum login, senha ou perfil
  antigo é migrado.
- As linhas antigas ficam, sem dar acesso, porque estadias, empréstimos,
  contratos, históricos e solicitações apontam para elas.
- Quem entra pelo CAAF ganha uma linha nova, só com nome e `caaf_id`
  (`app/features/usuarios/service.py`). `login`, `perfil` e senhas ficam vazios.
- Nada dos usuários antigos é mantido, nem o nome, e não há ligação entre
  usuário antigo e novo. Registro antigo aparece como "Usuário antigo"
  (`Usuario.nome_exibido`); registro novo, com o nome da pessoa no CAAF.
- O autor do histórico é sempre o usuário do login, não o `id_usuario`
  enviado pela tela.

Limpeza, em etapa à parte: com o login novo em uso, backup feito e confirmação
do responsável, apagar nome, login, senha, `senha_hash` e perfil das linhas com
`caaf_id` vazio. As linhas ficam, porque os registros apontam para elas.
Depois, remover as colunas sem uso, inclusive `trocar_senha`.

A migração do sistema antigo (`app/scripts/etl_migracao.py`) nem lê a tabela
`usuario`: cria um único "Usuário antigo" e liga a ele os registros importados.
A limpeza acima vale só para bancos carregados antes dessa mudança, assim como
`python -m app.scripts.hash_senhas_pendentes --confirmar`, que tira do texto
plano as senhas que tenham vindo junto.

## Tipo:
- Suporte/infraestrutura (autor dos registros)

## Status:
- Migrado para o login do CAAF.
