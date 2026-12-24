"""Quem aparece como autor: "Usuário antigo" ou o nome da pessoa no CAAF."""

from datetime import date, datetime

import pytest

from app.features.emprestimos.models import Emprestimo, EmprestimoHistorico
from app.features.estadias.models import Estadia, EstadiaHistorico, SituacaoEstadia
from app.features.materiais.models import Material
from app.features.pessoas.models import Pessoa
from app.features.quartos.models import Quarto
from tests.caaf import cabecalho

ANTIGO = "Usuário antigo"


@pytest.fixture()
def registros(db_session, usuario_legado, local_casa) -> dict:
    """Empréstimo e estadia feitos por um usuário antigo, com histórico."""
    pessoa = Pessoa(nome="Maria", data_nascimento=date(1990, 1, 1), data_cadastro=date.today())
    quarto = Quarto(numero="11", leito=4)
    material = Material(
        descricao="Cadeira",
        situacao="Disponível",
        id_local=local_casa.id,
        disponivel_emprestimo=True,
    )
    db_session.add_all([pessoa, quarto, material])
    db_session.flush()
    emprestimo = Emprestimo(id_pessoa=pessoa.id, id_usuario=usuario_legado.id, situacao="Pendente")
    estadia = Estadia(
        id_pessoa=pessoa.id,
        id_quarto=quarto.id,
        id_usuario=usuario_legado.id,
        data_entrada=datetime(2020, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add_all([emprestimo, estadia])
    db_session.flush()
    campos = {
        "id_usuario": usuario_legado.id,
        "tipo": "Inclusão",
        "observacao": "Antiga",
        "data_cadastro": datetime(2020, 1, 1),
    }
    db_session.add_all(
        [
            EmprestimoHistorico(id_emprestimo=emprestimo.id, **campos),
            EstadiaHistorico(id_estadia=estadia.id, **campos),
        ]
    )
    db_session.commit()
    return {
        "pessoa": pessoa.id,
        "quarto": quarto.id,
        "material": material.id,
        "emprestimo": f"/api/emprestimos/{emprestimo.id}",
        "estadia": f"/api/estadias/{estadia.id}",
        "antigo": usuario_legado.id,
    }


def _autores(client, rota: str, headers: dict) -> list[tuple[str, str]]:
    corpo = client.get(f"{rota}/historico", headers=headers).json()
    return [(h["tipo"], h["nome_usuario"]) for h in corpo]


def test_registro_antigo_aparece_como_usuario_antigo(
    client, registros, usuario_geral, usuario_legado
):
    headers = cabecalho(usuario_geral)

    for rota in (registros["emprestimo"], registros["estadia"]):
        assert _autores(client, rota, headers) == [("Inclusão", ANTIGO)]
        for caminho in (rota, f"{rota}/historico"):
            assert usuario_legado.nome not in client.get(caminho, headers=headers).text
    assert client.get(registros["estadia"], headers=headers).json()["nome_usuario"] == ANTIGO


def test_mudancas_em_emprestimo_antigo_ficam_com_quem_entrou(client, registros, usuario_geral):
    # A tela reenvia o autor original; o histórico tem de usar o login.
    headers = cabecalho(usuario_geral)
    rota, antigo = registros["emprestimo"], registros["antigo"]
    item = {"id_material": registros["material"], "id_usuario": antigo, "situacao": "Pendente"}

    respostas = [
        client.put(
            rota,
            json={"id_pessoa": registros["pessoa"], "id_usuario": antigo, "observacao": "Nova"},
            headers=headers,
        ),
        client.post(f"{rota}/itens", json=item, headers=headers),
    ]
    id_item = respostas[1].json()["id"]
    respostas += [
        client.put(f"{rota}/itens/{id_item}", json=item, headers=headers),
        client.post(f"{rota}/renovar", json={"id_usuario": antigo, "dias": 5}, headers=headers),
        client.post(f"{rota}/devolver", json={"id_usuario": antigo}, headers=headers),
    ]

    assert [r.status_code for r in respostas] == [200, 201, 200, 200, 200]
    autores = _autores(client, rota, headers)
    assert autores[-1] == ("Inclusão", ANTIGO)
    assert sorted(autores[:-1]) == [
        ("Alteração", usuario_geral.nome),
        ("Item alterado", usuario_geral.nome),
        ("Item alterado", usuario_geral.nome),
        ("Item incluído", usuario_geral.nome),
        ("Renovação", usuario_geral.nome),
    ]
    # O empréstimo continua do autor original.
    assert client.get(rota, headers=headers).json()["id_usuario"] == antigo


def test_mudancas_em_estadia_antiga_ficam_com_quem_entrou(client, registros, usuario_geral):
    headers = cabecalho(usuario_geral)
    rota, antigo = registros["estadia"], registros["antigo"]

    alterada = client.put(
        rota,
        json={
            "id_pessoa": registros["pessoa"],
            "id_quarto": registros["quarto"],
            "id_usuario": antigo,
            "data_entrada": "2020-01-01T00:00:00",
            "situacao": "Aguardando retorno",
        },
        headers=headers,
    )
    encerrada = client.post(f"{rota}/encerrar", json={"id_usuario": antigo}, headers=headers)

    assert (alterada.status_code, encerrada.status_code) == (200, 200)
    assert sorted(_autores(client, rota, headers)) == [
        ("Alteração", usuario_geral.nome),
        ("Encerramento", usuario_geral.nome),
        ("Inclusão", ANTIGO),
    ]
    assert encerrada.json()["nome_usuario"] == ANTIGO


@pytest.mark.usefixtures("hoje_fixo")
def test_registro_novo_mostra_o_nome_do_caaf(client, registros, usuario_geral):
    headers = cabecalho(usuario_geral)
    base = {"id_pessoa": registros["pessoa"], "id_usuario": usuario_geral.id}
    item = {"id_material": registros["material"], "id_usuario": usuario_geral.id}
    emprestimo = client.post(
        "/api/emprestimos", json={**base, "itens": [item]}, headers=headers
    ).json()
    estadia = client.post(
        "/api/estadias",
        json={
            **base,
            "id_quarto": registros["quarto"],
            "data_entrada": "2026-12-21T00:00:00",
            "situacao": "Em acompanhamento",
        },
        headers=headers,
    ).json()

    assert estadia["nome_usuario"] == usuario_geral.nome
    historicos = _autores(client, f"/api/emprestimos/{emprestimo['id']}", headers) + _autores(
        client, f"/api/estadias/{estadia['id']}", headers
    )
    assert len(historicos) == 3
    assert {nome for _, nome in historicos} == {usuario_geral.nome}
