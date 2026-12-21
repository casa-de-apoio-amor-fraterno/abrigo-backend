# Abrigo — Backend

Backend em Python (FastAPI) do sistema de gestão da **Casa de Apoio Amor
Fraterno**.

> **Este é um projeto de uma organização sem fins lucrativos (ONG).** O
> código é aberto para que voluntários e desenvolvedores da comunidade
> possam contribuir gratuitamente com a manutenção e evolução do sistema
> usado pela instituição. Nenhuma receita é gerada a partir deste software;
> contribuições de código são bem-vindas via *pull request*.

## Contexto

Este projeto substitui o **abrigo-legacy** ("Argos — Controle de
Atendimento"), um sistema desktop em Delphi com banco **MySQL 5.5** usado
hoje pela Casa de Apoio Amor Fraterno para controlar atendimentos, estadias,
voluntários, empréstimos de materiais e acompanhamento social de pessoas
atendidas. Este backend expõe uma API REST consumida pelo
[`abrigo-frontend`](https://github.com/casa-de-apoio-amor-fraterno/abrigo-frontend) (Angular).

O banco de dados do sistema novo é **PostgreSQL + pgvector** (não MySQL) —
ver [`docs/migracao-postgres.md`](docs/migracao-postgres.md) para a decisão
completa e o plano de migração dos dados.

**Atenção:** os dados e credenciais do sistema legado (banco MySQL de
produção, arquivos `.mwb`, backups) **não fazem parte deste repositório** e
não devem ser commitados aqui — eles ficam apenas no ambiente local/da
instituição.

## Tecnologias

- Python 3.12+
- FastAPI
- SQLAlchemy 2.x (ORM)
- Pydantic / pydantic-settings
- Alembic (migrações de banco)
- PostgreSQL + [pgvector](https://github.com/pgvector/pgvector) (via psycopg) —
  ver [`docs/migracao-postgres.md`](docs/migracao-postgres.md)
- Pytest

## Estrutura

```txt
app/
├── core/
│   ├── config.py       -> configurações (variáveis de ambiente)
│   └── database.py     -> engine, sessão, Base declarativa
│
├── features/
│   {area-de-negocio}/
│       models.py       -> modelo SQLAlchemy (tabela)
│       schemas.py       -> DTOs Pydantic (request/response)
│       service.py        -> regra de negócio / acesso a dados
│       router.py         -> endpoints FastAPI
│       {rotina}.legacy.md -> origem no sistema Delphi legado
│
└── main.py              -> criação do app, registro de routers
```

### Mapeamento do sistema legado (Delphi) para as áreas do backend

| Unit Delphi (`fonte/Unt/...`) | Feature proposta (`app/features/...`) |
| --- | --- |
| `Pessoa` (cadastro, avaliação social, composição familiar) | `pessoas/` (implementado como referência) |
| `Voluntario` | `voluntarios/` |
| `Estadia` | `estadias/` |
| `Emprestimo` | `emprestimos/` |
| `Material` | `materiais/` |
| `Procedimento` / `ProcedimentoRealizado` | `procedimentos/` |
| `Acompanhamento` | `acompanhamentos/` |
| `Hospital` / `Municipio` / `Estado` | `cadastros_base/` |
| `Quarto` / `Disponibilidade` | `quartos/` |
| `Usuario` | `usuarios/` (autor dos registros; o login é do CAAF, ver `auth/`) |

Cada feature nova deve seguir o mesmo padrão da feature `pessoas/` (que serve
de referência) e documentar sua origem em um `.legacy.md`.

## Banco de dados: PostgreSQL novo, populado por ETL do MySQL legado

O MySQL 5.5 de produção (desde 2013) tem dados reais de pessoas atendidas,
estadias, voluntários etc., mas o **destino** é um Postgres novo — os dados
chegam lá via ETL (`pgloader`), não por migração in-place. Ver
[`docs/migracao-postgres.md`](docs/migracao-postgres.md) para a decisão e o
plano completo.

Uma vez que o Postgres novo tiver dados reais, a regra de sempre passa a
valer: migrações Alembic (`alembic/versions/`) devem ser **aditivas**
(`ALTER TABLE ... ADD COLUMN`, novas tabelas) — nunca `DROP`/recriar uma
tabela com dado real sem antes migrar o conteúdo para o novo formato.

Ao mapear uma tabela do dump legado num `models.py` novo, usar os mesmos
nomes de coluna reais (confirmados no dump, não só nos formulários Delphi —
ver `pessoa.legacy.md` para um caso em que o formulário escondia uma coluna
que existe de verdade) em vez de inventar um schema do zero.

### Login e autor dos registros

O login, os usuários e os perfis são do CAAF. O Abrigo não guarda senha nem
emite token:

1. O frontend obtém do CAAF um token assinado, válido por cerca de 15 minutos.
2. O backend confere a assinatura com a chave pública (`CAAF_JWKS_URL`) e só
   aceita quem tem perfil no setor `abrigo`: `geral` ou `assistente_social`.
3. No primeiro acesso, a pessoa ganha uma linha em `usuario` com o nome e o id
   do CAAF (`caaf_id`). É o `id_usuario` dessa linha que os registros guardam.

As linhas antigas de `usuario` não dão acesso e ficam só porque os registros
apontam para elas. Na API e nas telas, aparecem como "Usuário antigo". Ver
[`usuario.legacy.md`](app/features/usuarios/usuario.legacy.md).

## Instalação e execução local

### Pré-requisitos

- **Python 3.12+**
- **PostgreSQL 14+ com a extensão [pgvector](https://github.com/pgvector/pgvector)
  instalada no servidor** — não é só um pacote Python, precisa estar
  disponível no Postgres em si. O jeito mais simples é rodar via Docker, que
  já vem com a extensão pronta (não precisa compilar nada):

  ```bash
  docker run --name abrigo-postgres -e POSTGRES_PASSWORD=postgres \
    -e POSTGRES_DB=abrigo -p 5432:5432 -d pgvector/pgvector:pg16
  ```

  Se preferir instalar o Postgres direto na máquina (sem Docker), instale a
  extensão separadamente (`apt install postgresql-16-pgvector` no
  Ubuntu/Debian, ou compile a partir do
  [repositório oficial](https://github.com/pgvector/pgvector) — no Windows,
  via [StackBuilder](https://www.postgresql.org/download/windows/) se
  disponível para a sua versão, ou WSL).
- **Git**

### Passo a passo

```bash
git clone https://github.com/casa-de-apoio-amor-fraterno/abrigo-backend.git
cd abrigo-backend

python -m venv .venv
.venv\Scripts\activate          # Windows (Linux/macOS: source .venv/bin/activate)
pip install -r requirements-dev.txt

copy .env.example .env          # Windows (Linux/macOS: cp .env.example .env)
# edite o .env se a sua senha/porta/nome do banco Postgres for diferente do padrão
```

Com o Postgres rodando (Docker ou local), aplique as migrações:

```bash
alembic upgrade head
```

Suba a API:

```bash
uvicorn app.main:app --reload
```

A API sobe em `http://localhost:8000`; documentação interativa (Swagger) em
`http://localhost:8000/docs`. Teste rápido:

```bash
curl http://localhost:8000/api/health
# {"status":"ok"}
```

Para entrar, o CAAF (`caaf-backend` e `caaf-frontend`) também precisa estar
rodando, com o endereço do Abrigo em `URLS_SETORES` e um usuário com perfil
no setor `abrigo`.

### Testes e lint

```bash
pytest        # testes
ruff check .  # lint
```

### Outros comandos úteis

```bash
python -m app.scripts.hash_senhas_pendentes --confirmar  # hasheia em lote senha legada em texto plano
```

### Rodando junto com o frontend

O [`abrigo-frontend`](https://github.com/casa-de-apoio-amor-fraterno/abrigo-frontend)
espera esta API em `http://localhost:8000` (via proxy do `ng serve`, ver o
README do frontend) — suba os dois em terminais separados.

## Licença

[MIT](LICENSE).
