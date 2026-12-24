from datetime import date, datetime

import pytest

from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.estadias.models import Estadia, SituacaoEstadia, TipoPessoaEstadia
from tests.caaf import cabecalho, cabecalho_token

URL = "/api/relatorios/totais"
NOVEMBRO = {"de": "2026-11-01", "ate": "2026-11-30"}


@pytest.fixture()
def dados(db_session, usuario_geral):
    def estadia(pessoa, entrada, saida=None, tipo=TipoPessoaEstadia.PACIENTE):
        # Como no sistema: a estadia encerrada fica com `ativo` falso.
        return Estadia(
            id_pessoa=pessoa,
            id_quarto=1,
            id_usuario=usuario_geral.id,
            data_entrada=entrada,
            data_saida=saida,
            tipo_pessoa=tipo,
            situacao=SituacaoEstadia.FINALIZADA if saida else SituacaoEstadia.EM_ACOMPANHAMENTO,
            ativo=saida is None,
            observacao="Texto reservado",
        )

    def emprestimo(dia, devolvido=None, ativo=True):
        return Emprestimo(
            id_pessoa=1,
            id_usuario=usuario_geral.id,
            situacao="Devolvido" if devolvido else "Pendente",
            data_emprestimo=dia,
            data_devolucao_efetiva=devolvido,
            ativo=ativo,
        )

    acompanhante = TipoPessoaEstadia.ACOMPANHANTE
    db_session.add_all(
        [
            estadia(1, datetime(2026, 11, 1, 0, 0), datetime(2026, 11, 3, 9)),
            estadia(1, datetime(2026, 11, 30, 23, 59)),
            estadia(2, datetime(2026, 11, 30, 8), tipo=acompanhante),
            estadia(3, datetime(2026, 10, 31, 23, 59), datetime(2026, 11, 3, 10)),
            estadia(4, datetime(2026, 12, 1, 0, 0)),
        ]
    )
    novembro = emprestimo(date(2026, 11, 30))
    db_session.add_all(
        [
            novembro,
            emprestimo(date(2026, 10, 5), devolvido=date(2026, 11, 10)),
            emprestimo(date(2026, 11, 12), ativo=False),
        ]
    )
    db_session.flush()
    db_session.add_all(
        [EmprestimoItem(id_emprestimo=novembro.id, id_material=m, situacao="x") for m in (1, 2)]
    )
    db_session.commit()
    return cabecalho(usuario_geral)


def test_permissao(client):
    assert client.get(URL, params=NOVEMBRO).status_code == 401
    sem_acesso = cabecalho_token(setores={"central": "gerente"})
    assert client.get(URL, params=NOVEMBRO, headers=sem_acesso).status_code == 403


def test_totais_do_mes_por_dia(client, dados):
    r = client.get(URL, params=NOVEMBRO, headers=dados)
    assert r.status_code == 200, r.text
    assert {n["rotulo"]: n["valor"] for n in r.json()["numeros"]} == {
        "Estadias iniciadas": 3,
        "Pessoas diferentes": 2,
        "Estadias de pacientes": 2,
        "Estadias de acompanhantes": 1,
        "Empréstimos": 1,
        "Materiais emprestados": 2,
    }
    estadias, emprestimos = r.json()["tabelas"]
    assert estadias["titulo"] == "Estadias por dia"
    assert estadias["linhas"] == [["01/11/2026", 1, 0], ["03/11/2026", 0, 2], ["30/11/2026", 2, 0]]
    assert estadias["total"] == ["Total", 3, 2]
    assert emprestimos["linhas"] == [["10/11/2026", 0, 1], ["30/11/2026", 1, 0]]
    assert "reservado" not in r.text


def test_periodo_longo_agrupa_por_mes(client, dados):
    r = client.get(URL, params={"de": "2026-10-01", "ate": "2026-12-31"}, headers=dados)
    estadias = r.json()["tabelas"][0]
    assert estadias["titulo"] == "Estadias por mês"
    assert estadias["linhas"] == [["10/2026", 1, 0], ["11/2026", 3, 2], ["12/2026", 1, 0]]


def test_datas_invalidas_e_periodo_vazio(client, dados):
    for de, ate in (("2026-11-30", "2026-11-01"), ("0001-01-01", "9999-12-31")):
        assert client.get(URL, params={"de": de, "ate": ate}, headers=dados).status_code == 422
    vazio = client.get(URL, params={"de": "2020-01-01", "ate": "2020-01-31"}, headers=dados).json()
    assert {n["valor"] for n in vazio["numeros"]} == {0}
    assert vazio["tabelas"][0]["total"] == ["Total", 0, 0]
