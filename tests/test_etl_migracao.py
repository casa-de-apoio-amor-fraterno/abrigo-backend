import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.features.estadias.models import Estadia
from app.features.estados.models import Estado
from app.features.usuarios.models import Usuario
from app.scripts import etl_migracao
from app.scripts.etl_migracao import _resincronizar_sequencia, _validar_identificador


def test_resincronizar_sequencia_ignora_bancos_nao_postgres(db_session):
    """SQLite (usado nos testes) não tem `setval`/sequences do Postgres —
    a função deve simplesmente não fazer nada, sem levantar erro."""
    _resincronizar_sequencia(db_session, Estado)


def test_validar_identificador_aceita_nomes_de_tabela_conhecidos():
    for nome in ("pessoa", "estadia_acompanhante", "id_pessoa"):
        assert _validar_identificador(nome) == nome


@pytest.mark.parametrize(
    "identificador_malicioso",
    ["pessoa; DROP TABLE usuario;--", "pessoa`; DROP TABLE usuario;--", "", "1pessoa"],
)
def test_validar_identificador_recusa_entrada_maliciosa(identificador_malicioso):
    with pytest.raises(ValueError):
        _validar_identificador(identificador_malicioso)


@pytest.fixture()
def legado(tmp_path, db_session, monkeypatch):
    """Sistema antigo com duas estadias, de autores diferentes. Não tem a tabela
    `usuario`: se a carga tentar ler, falha."""
    url = f"sqlite:///{tmp_path / 'legado.db'}"
    origem = create_engine(url)
    tabelas = {nome for nome, _, _ in etl_migracao.TABELAS_SIMPLES} | {"material", "acompanhamento"}
    with origem.begin() as c:
        for tabela in tabelas - {"estadia"}:
            c.execute(text(f"CREATE TABLE {tabela} (vazia INTEGER)"))
        c.execute(
            text(
                "CREATE TABLE estadia AS SELECT 1 id_estadia, 5 id_pessoa, 3 id_quarto, "
                "7 id_usuario, '2020-01-01' data_entrada, NULL data_saida, 'Finalizada' situacao, "
                "'Paciente' tipo_pessoa, NULL tempo_estadia, NULL observacao, 'Sim' ativo "
                "UNION ALL SELECT 2, 6, 3, 9, '2020-01-02', NULL, 'Finalizada', 'Paciente', NULL, NULL, 'Sim'"
            )
        )
    origem.dispose()
    monkeypatch.setattr(etl_migracao, "SessionLocal", sessionmaker(bind=db_session.get_bind()))
    return url


def test_carga_nao_traz_usuarios_antigos(legado, db_session):
    # Quem já entrou pelo CAAF não atrapalha a carga.
    db_session.add(Usuario(nome="Ana Teste", caaf_id=1))
    db_session.commit()
    etl_migracao.executar(legado, confirmar=True)

    antigo = db_session.query(Usuario).filter(Usuario.caaf_id.is_(None)).one()
    assert (antigo.nome, antigo.login, antigo.senha, antigo.senha_hash, antigo.perfil) == (
        "Usuário antigo", None, None, None, None
    )  # fmt: skip
    assert antigo.ativo is False
    assert {e.id_usuario for e in db_session.query(Estadia)} == {antigo.id}

    with pytest.raises(SystemExit, match="já tem dados em estadia"):
        etl_migracao.executar(legado, confirmar=True)
    assert db_session.query(Usuario).count() == 2


def test_simulacao_nao_grava_nada(legado, db_session):
    etl_migracao.executar(legado, confirmar=False)
    assert db_session.query(Usuario).count() == db_session.query(Estadia).count() == 0
