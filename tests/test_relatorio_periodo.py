from datetime import date, datetime

import pytest

from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.estadias.models import Estadia, SituacaoEstadia, TipoPessoaEstadia
from app.features.materiais.models import Material
from app.features.materiais_locais.models import MaterialLocal
from app.features.pessoas.models import Pessoa
from app.features.quartos.models import Quarto
from app.features.usuarios.models import Usuario
from tests.caaf import cabecalho

DATAS = "de=2025-03-01&ate=2025-03-31"


@pytest.fixture
def usuario(db_session):
    usuario = Usuario(caaf_id=101, nome="Joana", perfil="geral")
    db_session.add(usuario)
    db_session.commit()
    return usuario


def _resumo(client, usuario, tipo: str, parametros: str) -> dict:
    resposta = client.get(f"/api/relatorios/{tipo}/resumo?{parametros}", headers=cabecalho(usuario))
    assert resposta.status_code == 200, resposta.text
    return {i["rotulo"]: i["valor"] for i in resposta.json()["itens"]}


def test_datas_incluem_o_primeiro_e_o_ultimo_dia(client, db_session, usuario):
    local = MaterialLocal(nome="Casa")
    quarto = Quarto(numero="1", leito="A")
    dias = [date(2025, 2, 28), date(2025, 3, 1), date(2025, 3, 31), date(2025, 4, 1)]
    pessoas = [Pessoa(nome="Ana", data_nascimento=date(1990, 1, 1), data_cadastro=d) for d in dias]
    db_session.add_all([local, quarto, *pessoas])
    db_session.commit()
    material = Material(descricao="Andador", situacao="Disponível", id_local=local.id)
    db_session.add(material)
    db_session.commit()
    for pessoa, dia in zip(pessoas, dias, strict=True):
        emprestimo = Emprestimo(
            id_pessoa=pessoa.id,
            id_usuario=usuario.id,
            situacao="Devolvido",
            data_emprestimo=dia,
            ativo=True,
        )
        db_session.add(emprestimo)
        db_session.commit()
        db_session.add_all(
            [
                EmprestimoItem(
                    id_emprestimo=emprestimo.id, id_material=material.id, situacao="Devolvido"
                ),
                Estadia(
                    id_pessoa=pessoa.id,
                    id_quarto=quarto.id,
                    id_usuario=usuario.id,
                    data_entrada=datetime(dia.year, dia.month, dia.day, 23, 30),
                    situacao=SituacaoEstadia.FINALIZADA,
                    tipo_pessoa=TipoPessoaEstadia.PACIENTE,
                ),
            ]
        )
        db_session.commit()

    periodo = "(01/03/2025 a 31/03/2025)"
    assert _resumo(client, usuario, "pessoas", DATAS)[f"Novos cadastros {periodo}"] == "2"
    assert _resumo(client, usuario, "estadias", DATAS)[f"Novas estadias {periodo}"] == "2"
    assert _resumo(client, usuario, "emprestimos", DATAS)[f"Itens emprestados {periodo}"] == "2"
    for tipo in ("pessoas", "estadias", "emprestimos"):
        grafico = client.get(
            f"/api/relatorios/{tipo}/resumo?{DATAS}", headers=cabecalho(usuario)
        ).json()["grafico"]
        assert grafico["titulo"].endswith("por dia")
        # O mês inteiro, com zero nos dias sem movimento.
        assert len(grafico["pontos"]) == 31
        assert grafico["pontos"][0] == {"rotulo": "01/03/2025", "valor": 1}
        assert grafico["pontos"][1] == {"rotulo": "02/03/2025", "valor": 0}
        assert grafico["pontos"][-1] == {"rotulo": "31/03/2025", "valor": 1}
        pdf = client.get(f"/api/relatorios/{tipo}/pdf?{DATAS}", headers=cabecalho(usuario))
        assert pdf.status_code == 200
        assert pdf.content.startswith(b"%PDF")


def test_periodo_pronto_continua_valendo(client, db_session, usuario):
    db_session.add(Pessoa(nome="Ana", data_nascimento=date(1990, 1, 1), data_cadastro=date.today()))
    db_session.commit()
    assert _resumo(client, usuario, "pessoas", "periodo=semanal") == {
        "Novos cadastros (última semana)": "1",
        "Total de pessoas cadastradas (geral)": "1",
    }


@pytest.mark.parametrize(
    ("parametros", "mensagem"),
    [
        ("de=2025-03-01", "Informe as duas datas"),
        ("de=2025-03-02&ate=2025-03-01", "A data inicial precisa vir antes da final"),
        ("de=0025-03-01&ate=2025-03-01", "Confira o ano das datas"),
    ],
)
def test_datas_invalidas(client, usuario, parametros, mensagem):
    resposta = client.get(
        f"/api/relatorios/pessoas/resumo?{parametros}", headers=cabecalho(usuario)
    )
    assert resposta.status_code == 422
    assert resposta.json()["detail"] == mensagem


def test_grafico_por_mes_e_vazio(client, db_session, usuario):
    def grafico(parametros: str):
        resposta = client.get(
            f"/api/relatorios/pessoas/resumo?{parametros}", headers=cabecalho(usuario)
        )
        assert resposta.status_code == 200, resposta.text
        return resposta.json()["grafico"]

    assert grafico("de=2025-01-01&ate=2025-12-31") is None
    db_session.add_all(
        Pessoa(nome="Ana", data_nascimento=date(1990, 1, 1), data_cadastro=d)
        for d in (date(2024, 11, 5), date(2024, 11, 20), date(2025, 1, 2))
    )
    db_session.commit()
    por_mes = grafico("de=2024-11-01&ate=2025-02-28")
    assert por_mes["titulo"] == "Novos cadastros por mês"
    assert [(p["rotulo"], p["valor"]) for p in por_mes["pontos"]] == [
        ("11/2024", 2),
        ("12/2024", 0),
        ("01/2025", 1),
        ("02/2025", 0),
    ]
    # O que ainda não chegou fica de fora.
    ultimo = grafico("de=2025-01-01&ate=2100-12-31")["pontos"][-1]["rotulo"]
    assert ultimo == f"{date.today():%m/%Y}"
