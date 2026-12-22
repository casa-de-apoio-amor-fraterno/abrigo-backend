# Planejamento — instalação em rede local (cliente)

Objetivo: rodar o Abrigo numa máquina da instituição, acessível pelos
demais computadores da mesma rede, **sem nuvem**, e migrar os dados do
MySQL legado que eles já têm lá. Evolui o `docs/build-de-teste.md` (que era
um passo a passo manual) para scripts repetíveis.

## Topologia

```
 PC da casa (servidor)                          Outros PCs / celulares
┌────────────────────────────────────┐           (mesma rede)
│ uvicorn :8000  (API + Angular build)│◄──────── http://<IP-do-servidor>:8000
│ PostgreSQL 17  :5432 (só localhost) │
│ MySQL legado   :3306 (só leitura p/ ETL)│
└────────────────────────────────────┘
```

- Uma porta só (8000): o backend serve o build do Angular (`app/main.py`),
  sem CORS nem proxy.
- O Postgres escuta apenas em localhost; só o firewall da porta 8000 é aberto,
  e somente no perfil de rede **Privada**.
- O MySQL legado **só é lido** pelo ETL; continua intacto para o sistema
  antigo (Argos) enquanto os dois coexistirem.

## Scripts (`abrigo-backend/scripts/`)

| Script | Para quê |
|---|---|
| `instalar.bat` / `instalar.ps1` | Instala Python 3.12, Node LTS, PostgreSQL 17 (e Git se faltar o frontend) via `winget`; cria banco/usuário; gera `.env` com segredos aleatórios; `.venv` + dependências; build do frontend; `alembic upgrade head`; usuário `admin`; regra de firewall; `-AutoStart` registra no boot. Idempotente. |
| `iniciar.bat` / `iniciar.ps1` | Sobe o sistema em `0.0.0.0:8000` (aplica migrações pendentes antes). |
| `migrar-dados.ps1` | ETL MySQL → Postgres. **Dry-run por padrão**; `-Confirmar` grava e hasheia as senhas. |
| `backup.ps1` | `pg_dump` com rotação (padrão: 30 arquivos em `C:\Backups\abrigo`). |

Layout esperado: `abrigo-backend` e `abrigo-frontend` como pastas irmãs
(se o frontend não existir, o instalador clona do GitHub).

## Roteiro de implantação

1. **Preparar a máquina**: Windows 10/11 com `winget` (App Installer),
   internet durante a instalação, IP fixo ou reserva de DHCP no roteador
   (senão o endereço muda), rede marcada como **Privada**.
2. **Instalar**: clonar `abrigo-backend` (e, opcionalmente, `abrigo-frontend`
   ao lado) e dar duplo clique em `scripts\instalar.bat`. Anotar a senha do
   `admin` mostrada no final (aparece uma única vez).
3. **Backup do MySQL legado** (`mysqldump`) antes de qualquer migração —
   mesmo o ETL só lendo.
4. **Dry-run da migração**: `scripts\migrar-dados.ps1` → conferir as
   contagens por tabela. Referência (dump de 2026-09-09): estado=27,
   hospital=13, municipio=5570, pessoa=5326, usuario=7, quarto=24,
   voluntario=39, material=1709, estadia=4421, estadia_acompanhante=624,
   avaliacao_social=1311, composicao_familiar=3604, emprestimo=2575,
   emprestimo_item=3488. O MySQL deles pode estar mais atual — o importante
   é a coerência com `SELECT COUNT(*)` no MySQL de origem.
5. **Migração real**: `scripts\migrar-dados.ps1 -Confirmar`. O script exige
   Postgres vazio; remove o `admin` do instalador (colidiria com os ids dos
   usuários legados) e o recria no fim com nova senha.
6. **Revisão manual**: os registros de `acompanhamento` ambíguos (paciente
   com 0 ou 2+ estadias) ficam pendentes e não são inseridos — listar com o
   cliente.
7. **Validação com a instituição**: login com um usuário legado real,
   abrir pessoa/estadia/empréstimo conhecidos, gerar um relatório.
8. **Operação**: `-AutoStart` (ou `iniciar.bat`), agendar `backup.ps1`
   diário, e **trocar a senha do `admin`**.

## Riscos e decisões

- **Sem HTTPS** na rede local: login e dados trafegam sem criptografia.
  Aceitável em LAN confiável; não expor a porta na internet/roteador.
- **Dados reais de pessoas atendidas (LGPD)** ficam nessa máquina: restringir
  acesso físico/conta do Windows e manter os backups em local protegido
  (idealmente cópia em pendrive/HD externo guardado).
- **pgvector não é instalado**: nenhuma coluna usa vetor; a migração 0001 já
  pula a extensão se indisponível (compilar no Windows exigiria Visual Studio).
- **Senhas legadas em texto plano** são hasheadas pelo `migrar-dados.ps1`
  logo após o ETL — não sobra texto plano no Postgres. O MySQL antigo
  continua com elas; isso é problema do sistema legado.
- **Coexistência**: se o Argos continuar sendo usado depois da migração, os
  dados divergem. Definir com a instituição uma data de corte (congelar o
  legado → rodar a migração real → só então virar a chave).
- **Postgres já instalado na máquina** (ex.: outro sistema): o instalador
  pergunta a senha do superusuário e só cria o banco/usuário `abrigo`;
  nada existente é alterado. Se houver MySQL compartilhado com outros bancos,
  o ETL só lê o banco informado.
- **Atualizações futuras**: `git pull` nos dois repos, `npm run build` no
  frontend, reiniciar (`iniciar.ps1` aplica as migrações Alembic).
- Requer internet só na instalação; depois roda offline.

## Pendente / não coberto

- Validar `instalar.ps1` numa máquina Windows limpa (a flag `--override` do
  instalador EDB para definir a senha do `postgres` ainda não foi exercitada
  aqui).
- Serviço Windows "de verdade" (NSSM) em vez de Tarefa Agendada — só vale
  se a tarefa se mostrar insuficiente.
- Nome amigável na rede (ex.: `http://abrigo`) via hosts/DNS do roteador.
