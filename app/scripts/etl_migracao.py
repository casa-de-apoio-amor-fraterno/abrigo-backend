"""ETL do MySQL legado (`sgf_abrigo`, MySQL 5.5) pro Postgres novo.

Uso:
    python -m app.scripts.etl_migracao --mysql-url mysql+pymysql://usuario:senha@host/sgf_abrigo [--confirmar]

Sem `--confirmar`, roda em modo dry-run: conecta nas duas bases, lê e
transforma cada tabela, mas não grava nada no Postgres — só imprime quantas
linhas seriam inseridas por tabela.

Pré-requisitos (ver docs/migracao-postgres.md):
1. NUNCA rodar contra o dump/produção diretamente na primeira tentativa.
   Restaurar o dump `sgf_abrigo*.sql` num MySQL local descartável primeiro,
   e apontar `--mysql-url` pra ele.
2. Rodar `alembic upgrade head` no Postgres alvo (schema vazio) antes deste
   script — ele só insere linhas, não cria tabelas.
3. O destino precisa estar sem cadastros: os ids são os do legado e
   colidiriam. O script confere antes de gravar.
4. Validar contagens de linha e uma amostra de registros antes de repetir
   contra o dump/produção real, num Postgres definitivo.

Este script foi escrito em Python (SQLAlchemy + pymysql pra ler o MySQL,
o `SessionLocal` da própria aplicação pra escrever no Postgres) no lugar de
pgloader — decisão registrada em docs/migracao-postgres.md: o ambiente onde
este projeto foi desenvolvido não tinha pgloader disponível, e a lógica de
transformação por tabela (datas zeradas, Sim/Não -> boolean, reconciliação
de `acompanhamento`) é mais fácil de escrever e testar em Python puro
(ver tests/test_etl_transformacoes.py e tests/test_etl_reconciliacao.py)
do que na DSL do pgloader.

Os usuários antigos não são migrados (decisão de 21/12/2026: login e senha
são do CAAF). A tabela `usuario` nem é lida; os registros que apontavam para
ela passam a apontar para um único "Usuário antigo".

A ordem de carga segue o mapa de FKs de docs/atividades.md: tabelas sem
dependência primeiro, depois `municipio` (depende de `estado`), `pessoa`
(depende de `estado`/`municipio`/`hospital`), `estadia` (depende de
`pessoa`/`quarto`/`usuario`), e por fim o que depende de `estadia`.
"""

import argparse
import re
import sys
from collections.abc import Callable

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.database import Base, SessionLocal
from app.features.avaliacao_social.models import AvaliacaoSocial
from app.features.composicao_familiar.models import ComposicaoFamiliar
from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.estadias.models import Estadia, EstadiaAcompanhante
from app.features.estados.models import Estado
from app.features.hospitais.models import Hospital
from app.features.materiais.models import Material
from app.features.materiais_locais.models import MaterialLocal
from app.features.municipios.models import Municipio
from app.features.pessoas.models import Pessoa, PessoaContato
from app.features.quartos.models import Quarto
from app.features.usuarios.models import USUARIO_ANTIGO, Usuario
from app.features.voluntarios.models import Voluntario, VoluntarioContato
from app.scripts.etl import transformacoes as t
from app.scripts.etl.reconciliacao import RegistroAcompanhamento, reconciliar

_IDENTIFICADOR_VALIDO = re.compile(r"^[a-z_][a-z0-9_]*$")


def _validar_identificador(nome: str) -> str:
    """Recusa qualquer coisa que não seja um identificador SQL simples antes
    de interpolar num f-string de query. Os nomes usados neste script são
    todos constantes internas (nunca vêm de input externo/usuário), mas essa
    trava evita que o padrão de interpolação crua vire um risco real se o
    código mudar no futuro."""
    if not _IDENTIFICADOR_VALIDO.match(nome):
        raise ValueError(f"Identificador de tabela/coluna inválido: {nome!r}")
    return nome


def _ler_tabela(conexao_origem, tabela: str) -> list[dict]:
    _validar_identificador(tabela)
    resultado = conexao_origem.execute(text(f"SELECT * FROM `{tabela}`"))
    return [dict(linha._mapping) for linha in resultado]


def _resincronizar_sequencia(sessao_destino: Session, modelo_destino: type[Base]) -> None:
    """Depois de inserir IDs explícitos (vindos do legado) numa tabela com
    PK `serial`/`identity`, a sequence do Postgres **não avança sozinha**
    (diferente do `AUTO_INCREMENT` do MySQL) — sem isso, o próximo `INSERT`
    sem `id` explícito (feito pela própria aplicação, ex.: `POST
    /api/pessoas`) colide com um id já existente. Não faz nada em bancos
    que não sejam Postgres (ex.: SQLite usado em testes)."""
    if sessao_destino.bind.dialect.name != "postgresql":
        return

    tabela = modelo_destino.__table__
    coluna_pk = next(iter(tabela.primary_key.columns)).name
    _validar_identificador(tabela.name)
    _validar_identificador(coluna_pk)
    sessao_destino.execute(
        text(
            f"SELECT setval(pg_get_serial_sequence('{tabela.name}', '{coluna_pk}'), "
            f"COALESCE((SELECT MAX({coluna_pk}) FROM {tabela.name}), 1))"
        )
    )
    sessao_destino.commit()


def _carregar_tabela(
    conexao_origem,
    sessao_destino: Session,
    tabela_origem: str,
    transformar: Callable[[dict], dict],
    modelo_destino: type[Base],
    confirmar: bool,
    id_usuario_antigo: int | None = None,
) -> int:
    linhas = _ler_tabela(conexao_origem, tabela_origem)
    transformadas = [transformar(linha) for linha in linhas]
    for linha in transformadas:
        if "id_usuario" in linha:
            linha["id_usuario"] = id_usuario_antigo

    print(f"  {tabela_origem} -> {modelo_destino.__tablename__}: {len(transformadas)} linha(s)")

    if confirmar and transformadas:
        sessao_destino.bulk_insert_mappings(modelo_destino, transformadas)
        sessao_destino.commit()
        _resincronizar_sequencia(sessao_destino, modelo_destino)

    return len(transformadas)


def _carregar_contatos(
    conexao_origem,
    sessao_destino: Session,
    tabela_origem: str,
    coluna_id_origem: str,
    coluna_fk_destino: str,
    modelo_contato: type[Base],
    confirmar: bool,
) -> int:
    """Separa o campo `telefone` (texto livre legado) de cada linha em
    contatos estruturados via `transformacoes.parse_contatos` (ver
    `app/features/pessoas/pessoa.legacy.md`, seção Contatos) e insere na
    tabela nova. Sem `id` explícito — são linhas novas, não existem no
    legado, o Postgres atribui o id (sem precisar resincronizar sequence)."""
    linhas = _ler_tabela(conexao_origem, tabela_origem)
    contatos = [
        {coluna_fk_destino: linha[coluna_id_origem], **contato}
        for linha in linhas
        for contato in t.parse_contatos(linha["telefone"])
    ]

    print(f"  {tabela_origem}.telefone -> {modelo_contato.__tablename__}: {len(contatos)} contato(s)")

    if confirmar and contatos:
        sessao_destino.bulk_insert_mappings(modelo_contato, contatos)
        sessao_destino.commit()

    return len(contatos)


def _carregar_materiais(
    conexao_origem, sessao_destino: Session, confirmar: bool
) -> int:
    """`material.local` virou uma FK pra `material_local` (id+nome, ver
    materiais_locais/models.py — decisão do time, 2026-09-26), então
    `material` não pode mais usar `_carregar_tabela` genérico: precisa
    seedar `material_local` com os nomes distintos ANTES, e resolver cada
    linha de `local` (texto) pro `id_local` correspondente."""
    linhas = _ler_tabela(conexao_origem, "material")
    transformadas = [t.transformar_material(linha) for linha in linhas]

    nomes_local = sorted({linha["local"] for linha in transformadas})
    locais = [{"nome": nome} for nome in nomes_local]
    print(f"  material.local -> material_local: {len(locais)} local(is) distinto(s)")

    if confirmar and locais:
        sessao_destino.bulk_insert_mappings(MaterialLocal, locais)
        sessao_destino.commit()
        _resincronizar_sequencia(sessao_destino, MaterialLocal)

    id_por_nome = {
        local.nome: local.id for local in sessao_destino.query(MaterialLocal).all()
    }
    for linha in transformadas:
        linha["id_local"] = id_por_nome.get(linha.pop("local"))

    print(f"  material -> material: {len(transformadas)} linha(s)")

    if confirmar and transformadas:
        sessao_destino.bulk_insert_mappings(Material, transformadas)
        sessao_destino.commit()
        _resincronizar_sequencia(sessao_destino, Material)

    return len(transformadas)


def _reconciliar_acompanhamento(
    conexao_origem, sessao_destino: Session, confirmar: bool
) -> None:
    registros_acompanhamento = [
        RegistroAcompanhamento(
            id_acompanhamento=linha["id_acompanhamento"],
            id_paciente=linha["id_paciente"],
            id_acompanhante=linha["id_acompanhante"],
        )
        for linha in _ler_tabela(conexao_origem, "acompanhamento")
    ]

    estadias = _ler_tabela(conexao_origem, "estadia")
    estadias_por_pessoa: dict[int, list[int]] = {}
    data_entrada_por_estadia: dict[int, object] = {}
    for estadia in estadias:
        estadias_por_pessoa.setdefault(estadia["id_pessoa"], []).append(estadia["id_estadia"])
        data_entrada_por_estadia[estadia["id_estadia"]] = t.datetime_zerado_para_none(
            estadia["data_entrada"]
        )

    resultado = reconciliar(registros_acompanhamento, estadias_por_pessoa)

    # `acompanhamento` não guarda data — usa a `data_entrada` da própria
    # estadia do paciente como aproximação (documentado em
    # app/features/estadias/estadia.legacy.md), já que
    # `EstadiaAcompanhante.data_entrada` é obrigatória.
    for reconciliado in resultado.reconciliados:
        reconciliado["data_entrada"] = data_entrada_por_estadia.get(reconciliado["id_estadia"])

    print(
        f"  acompanhamento -> estadia_acompanhante (reconciliado): "
        f"{len(resultado.reconciliados)} linha(s); "
        f"{len(resultado.pendentes_revisao_manual)} pendente(s) de revisão manual"
    )
    if resultado.pendentes_revisao_manual:
        print("  Pendentes (paciente com 0 ou 2+ estadias — não reconciliado automaticamente):")
        for pendente in resultado.pendentes_revisao_manual:
            print(
                f"    - acompanhamento.id={pendente.id_acompanhamento} "
                f"(paciente={pendente.id_paciente}, acompanhante={pendente.id_acompanhante})"
            )

    if confirmar and resultado.reconciliados:
        # Sem `id` explícito: são linhas sintéticas, não existem em
        # `estadia_acompanhante` no legado — deixa o Postgres atribuir o id.
        # A sequence já foi resincronizada em _carregar_tabela (linhas
        # originais de estadia_acompanhante vieram com id explícito), então
        # esses `INSERT`s sem id pegam o próximo valor livre corretamente.
        sessao_destino.bulk_insert_mappings(EstadiaAcompanhante, resultado.reconciliados)
        sessao_destino.commit()
        _resincronizar_sequencia(sessao_destino, EstadiaAcompanhante)


def _preencher_datas_emprestimo(conexao_origem, sessao_destino: Session, confirmar: bool) -> None:
    """`Emprestimo.data_emprestimo`/`data_devolucao`/`data_devolucao_efetiva`
    não vêm de `emprestimo` no legado — moraram em `emprestimo_item` até a
    migração `0029` (ver seu docstring e `transformacoes.datas_emprestimo_por_peso`).
    Roda depois que `emprestimo`/`emprestimo_item` já foram carregados
    (`TABELAS_SIMPLES`), escolhendo por empréstimo o item de maior peso
    (maior `data_devolucao - data_emprestimo`)."""
    linhas_item = _ler_tabela(conexao_origem, "emprestimo_item")
    datas_por_emprestimo = t.datas_emprestimo_por_peso(linhas_item)

    print(f"  emprestimo_item -> emprestimo.data_* (por peso): {len(datas_por_emprestimo)} empréstimo(s)")

    if confirmar:
        for id_emprestimo, datas in datas_por_emprestimo.items():
            sessao_destino.query(Emprestimo).filter(Emprestimo.id == id_emprestimo).update(datas)
        sessao_destino.commit()


TABELAS_SIMPLES: list[tuple[str, Callable[[dict], dict], type[Base]]] = [
    ("estado", t.transformar_estado, Estado),
    ("hospital", t.transformar_hospital, Hospital),
    ("quarto", t.transformar_quarto, Quarto),
    ("voluntario", t.transformar_voluntario, Voluntario),
    ("municipio", t.transformar_municipio, Municipio),
    ("pessoa", t.transformar_pessoa, Pessoa),
    ("estadia", t.transformar_estadia, Estadia),
    ("estadia_acompanhante", t.transformar_estadia_acompanhante, EstadiaAcompanhante),
    ("avaliacao_social", t.transformar_avaliacao_social, AvaliacaoSocial),
    ("composicao_familiar", t.transformar_composicao_familiar, ComposicaoFamiliar),
    ("emprestimo", t.transformar_emprestimo, Emprestimo),
    ("emprestimo_item", t.transformar_emprestimo_item, EmprestimoItem),
]


def _exigir_destino_vazio(sessao_destino: Session) -> None:
    modelos = [MaterialLocal, Material, *(modelo for _, _, modelo in TABELAS_SIMPLES)]
    ocupadas = [m.__tablename__ for m in modelos if sessao_destino.query(m).first() is not None]
    if ocupadas:
        raise SystemExit(f"Nada foi gravado: o destino já tem dados em {', '.join(ocupadas)}.")


def _criar_usuario_antigo(sessao_destino: Session) -> int:
    usuario = Usuario(nome=USUARIO_ANTIGO, ativo=False)
    sessao_destino.add(usuario)
    sessao_destino.commit()
    return usuario.id


def executar(mysql_url: str, confirmar: bool) -> None:
    engine_origem = create_engine(mysql_url)
    sessao_destino = SessionLocal()

    try:
        with engine_origem.connect() as conexao_origem:
            id_antigo = None
            if confirmar:
                _exigir_destino_vazio(sessao_destino)
                id_antigo = _criar_usuario_antigo(sessao_destino)

            print("Carregando tabelas (ordem respeita as FKs — ver docs/atividades.md):")

            # Fora de TABELAS_SIMPLES: precisa seedar `material_local` a
            # partir dos nomes distintos de `material.local` (texto) antes
            # de inserir `material` (ver `_carregar_materiais`) — a mesma
            # linha origina duas tabelas destino.
            _carregar_materiais(conexao_origem, sessao_destino, confirmar)

            for tabela_origem, transformar, modelo_destino in TABELAS_SIMPLES:
                _carregar_tabela(
                    conexao_origem, sessao_destino, tabela_origem, transformar, modelo_destino, confirmar, id_antigo
                )

            _preencher_datas_emprestimo(conexao_origem, sessao_destino, confirmar)

            _carregar_contatos(
                conexao_origem, sessao_destino, "pessoa", "id_pessoa", "id_pessoa", PessoaContato, confirmar
            )
            _carregar_contatos(
                conexao_origem,
                sessao_destino,
                "voluntario",
                "id_voluntario",
                "id_voluntario",
                VoluntarioContato,
                confirmar,
            )

            _reconciliar_acompanhamento(conexao_origem, sessao_destino, confirmar)

        if not confirmar:
            print(
                "\nModo dry-run — nada foi gravado no Postgres. Rode com --confirmar para aplicar."
            )
        else:
            print("\nCarga concluída.")
    finally:
        sessao_destino.close()
        engine_origem.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mysql-url",
        required=True,
        help="URL SQLAlchemy do MySQL de origem, ex.: mysql+pymysql://usuario:senha@localhost/sgf_abrigo",
    )
    parser.add_argument("--confirmar", action="store_true", help="Grava de verdade no Postgres alvo.")
    args = parser.parse_args()

    executar(args.mysql_url, args.confirmar)


if __name__ == "__main__":
    sys.exit(main())
