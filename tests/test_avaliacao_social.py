from datetime import date

from app.features.pessoas.models import Pessoa
from tests.caaf import cabecalho


def _criar_pessoa(db_session) -> Pessoa:
    pessoa = Pessoa(nome="Maria da Silva", data_nascimento=date(1990, 1, 1), data_cadastro=date.today())
    db_session.add(pessoa)
    db_session.commit()
    db_session.refresh(pessoa)
    return pessoa


def test_listar_sem_token_retorna_401(client, db_session):
    pessoa = _criar_pessoa(db_session)

    resposta = client.get(f"/api/pessoas/{pessoa.id}/avaliacoes-sociais")

    assert resposta.status_code == 401


def test_listar_com_perfil_errado_retorna_403(client, db_session, usuario_geral):
    pessoa = _criar_pessoa(db_session)

    resposta = client.get(
        f"/api/pessoas/{pessoa.id}/avaliacoes-sociais", headers=cabecalho(usuario_geral)
    )

    assert resposta.status_code == 403


def test_criar_e_listar_avaliacao_com_perfil_correto(client, db_session, usuario_assistente):
    pessoa = _criar_pessoa(db_session)

    resposta = client.post(
        f"/api/pessoas/{pessoa.id}/avaliacoes-sociais",
        json={"fumante": True, "residencia": "Alugada", "renda_mensal_familiar": "1.300,00"},
        headers=cabecalho(usuario_assistente),
    )
    assert resposta.status_code == 201
    assert resposta.json()["fumante"] is True

    resposta = client.get(
        f"/api/pessoas/{pessoa.id}/avaliacoes-sociais", headers=cabecalho(usuario_assistente)
    )
    assert resposta.status_code == 200
    assert len(resposta.json()) == 1


def test_atualizar_avaliacao(client, db_session, usuario_assistente):
    pessoa = _criar_pessoa(db_session)
    resposta = client.post(
        f"/api/pessoas/{pessoa.id}/avaliacoes-sociais",
        json={"residencia": "Própria"},
        headers=cabecalho(usuario_assistente),
    )
    avaliacao_id = resposta.json()["id"]

    resposta = client.put(
        f"/api/pessoas/{pessoa.id}/avaliacoes-sociais/{avaliacao_id}",
        json={"residencia": "Alugada", "casos_cancer_familia": "Sim"},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 200
    assert resposta.json()["residencia"] == "Alugada"
    assert resposta.json()["casos_cancer_familia"] == "Sim"


def test_atualizar_avaliacao_de_outra_pessoa_retorna_404(client, db_session, usuario_assistente):
    pessoa_1 = _criar_pessoa(db_session)
    pessoa_2 = Pessoa(nome="João Souza", data_nascimento=date(1985, 5, 5), data_cadastro=date.today())
    db_session.add(pessoa_2)
    db_session.commit()
    db_session.refresh(pessoa_2)

    resposta = client.post(
        f"/api/pessoas/{pessoa_1.id}/avaliacoes-sociais",
        json={},
        headers=cabecalho(usuario_assistente),
    )
    avaliacao_id = resposta.json()["id"]

    resposta = client.put(
        f"/api/pessoas/{pessoa_2.id}/avaliacoes-sociais/{avaliacao_id}",
        json={},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 404
