# Planejamento — instalação em rede local (cliente)

Objetivo: rodar o CAAF (login) e o Abrigo numa máquina da instituição, acessível pelos
demais computadores da mesma rede, **sem nuvem**, e migrar os dados do
MySQL legado que eles já têm lá. Evolui o `docs/build-de-teste.md` (que era
um passo a passo manual) para scripts repetíveis.

## Topologia

```
 PC da casa (servidor)                            Outros PCs / celulares
┌─────────────────────────────────────┐            (mesma rede)
│ CAAF   :8001  (login, usuários)     │◄──────── http://<IP-do-servidor>:8001
│ Abrigo :8000  (API + telas)         │◄──────── http://<IP-do-servidor>:8000
│ PostgreSQL 17 :5432 (só localhost)  │
│ MySQL legado  :3306 (só leitura p/ ETL)│
└─────────────────────────────────────┘
```

- **O CAAF é obrigatório:** o login do Abrigo é feito nele. Usuários e
  permissões são criados só lá.
- Os dois precisam ser abertos pelo **mesmo endereço** (o IP ou o nome do
  servidor), porque o navegador só envia o login assim. É o endereço que o
  instalador mostra no fim.
- Cada backend serve as próprias telas, sem proxy.
- O Postgres escuta apenas em localhost; só as portas 8000 e 8001 são abertas
  no firewall, e somente no perfil de rede **Privada**.
- O MySQL legado **só é lido** pelo ETL; continua intacto para o sistema
  antigo (Argos) enquanto os dois coexistirem.

## Scripts (`abrigo-backend/scripts/`)

| Script | Para quê |
|---|---|
| `instalar.bat` / `instalar.ps1` | Instala Python 3.12, Node LTS, PostgreSQL 17 (e Git, se faltar alguma pasta) via `winget`; cria os dois bancos; gera os `.env`; dependências, telas e migrações; chaves e primeiro administrador do CAAF; regras de firewall; `-AutoStart` registra no boot. Pode rodar de novo. |
| `iniciar.bat` / `iniciar.ps1` | Sobe o CAAF e o Abrigo (aplica migrações pendentes antes). |
| `migrar-dados.ps1` | ETL MySQL → Postgres do Abrigo. **Dry-run por padrão**; `-Confirmar` grava. Não traz usuários antigos. |
| `backup.ps1` | `pg_dump` dos dois bancos com rotação (padrão: 30 arquivos de cada em `C:\Backups\abrigo`). |

Layout esperado: `caaf-backend`, `caaf-frontend`, `abrigo-backend` e
`abrigo-frontend` como pastas irmãs. O instalador clona as que faltarem; as do
CAAF são de repositórios privados e pedem uma conta do GitHub com acesso.

## Roteiro de implantação

1. **Preparar a máquina**: Windows 10/11 com `winget` (App Installer),
   internet durante a instalação, IP fixo ou reserva de DHCP no roteador
   (senão o endereço muda), rede marcada como **Privada**.
2. **Instalar**: clonar `abrigo-backend` e dar duplo clique em
   `scripts\instalar.bat`. Ele pergunta o login e o nome do primeiro
   administrador e mostra um código. Com o código, a pessoa define a própria
   senha na página de primeiro acesso do CAAF.
3. **Backup do MySQL legado** (`mysqldump`) antes de qualquer migração —
   mesmo o ETL só lendo.
4. **Dry-run da migração**: `scripts\migrar-dados.ps1` → conferir as
   contagens por tabela. Referência (dump de 2026-09-09): estado=27,
   hospital=13, municipio=5570, pessoa=5326, quarto=24,
   voluntario=39, material=1709, estadia=4421, estadia_acompanhante=624,
   avaliacao_social=1311, composicao_familiar=3604, emprestimo=2575,
   emprestimo_item=3488. O MySQL deles pode estar mais atual — o importante
   é a coerência com `SELECT COUNT(*)` no MySQL de origem.
5. **Migração real**: `scripts\migrar-dados.ps1 -Confirmar`. O Abrigo precisa
   estar sem cadastros; quem já entrou pelo CAAF não atrapalha. Os registros
   antigos aparecem como feitos por "Usuário antigo".
6. **Revisão manual**: os registros de `acompanhamento` ambíguos (paciente
   com 0 ou 2+ estadias) ficam pendentes e não são inseridos — listar com o
   cliente.
7. **Usuários**: no CAAF, criar a equipe e dar a cada pessoa, inclusive ao
   administrador, o acesso ao Abrigo.
8. **Validação com a instituição**: entrar com um usuário novo, abrir
   pessoa/estadia/empréstimo conhecidos, gerar um relatório.
9. **Operação**: `-AutoStart` (ou `iniciar.bat`) e agendar `backup.ps1` diário.

## Riscos e decisões

- **Sem HTTPS** na rede local: login e dados trafegam sem criptografia.
  Aceitável em LAN confiável; não expor a porta na internet/roteador.
- **Dados reais de pessoas atendidas (LGPD)** ficam nessa máquina: restringir
  acesso físico/conta do Windows e manter os backups em local protegido
  (idealmente cópia em pendrive/HD externo guardado).
- **pgvector não é instalado**: nenhuma coluna usa vetor; a migração 0001 já
  pula a extensão se indisponível (compilar no Windows exigiria Visual Studio).
- **Usuários antigos não são migrados.** O ETL nem lê essa tabela.
- **Mudou o IP do servidor?** Corrigir o endereço nos dois `.env` e reiniciar.
- **Coexistência**: se o Argos continuar sendo usado depois da migração, os
  dados divergem. Definir com a instituição uma data de corte (congelar o
  legado → rodar a migração real → só então virar a chave).
- **Postgres já instalado na máquina** (ex.: outro sistema): o instalador
  pergunta a senha do superusuário e só cria os bancos/usuários `caaf` e `abrigo`;
  nada existente é alterado. Se houver MySQL compartilhado com outros bancos,
  o ETL só lê o banco informado.
- **Atualizações futuras**: `git pull` nos quatro repos e rodar `instalar.ps1`
  de novo: ele mantém os `.env`, os dados e os usuários.
- Requer internet só na instalação; depois roda offline.

## Pendente / não coberto

- **Central do Doador:** ainda não entra na instalação. Precisa do próprio
  banco, porta e endereço em `URLS_SETORES` do CAAF.
- Validar `instalar.ps1` numa máquina Windows limpa (a flag `--override` do
  instalador EDB para definir a senha do `postgres` ainda não foi exercitada
  aqui).
- Serviço Windows "de verdade" (NSSM) em vez de Tarefa Agendada — só vale
  se a tarefa se mostrar insuficiente.
- Nome amigável na rede (ex.: `http://abrigo`) via hosts/DNS do roteador.
