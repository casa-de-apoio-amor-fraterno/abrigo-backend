from datetime import date, datetime

import pytest

from app.features.solicitacoes_cadastro.models import SolicitacaoCadastroPaciente
from tests.caaf import cabecalho


def test_criar_solicitacao_nao_exige_login(client):
    # Público — é assim que o paciente se auto-cadastra pelo próprio
    # celular, sem sessão nenhuma (ver login.page + "Sou paciente").
    resposta = client.post(
        "/api/solicitacoes-cadastro",
        data={
            "nome": "Ana Maria Bona",
            "data_nascimento": "1990-01-01",
            "telefone": "42999990000",
            "cpf": "12345678900",
        },
    )

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["situacao"] == "Pendente"
    assert corpo["id_pessoa"] is None
    assert corpo["tem_foto"] is False


def test_listar_sem_token_retorna_401(client):
    resposta = client.get("/api/solicitacoes-cadastro")

    assert resposta.status_code == 401


def test_listar_com_token_retorna_pendentes(client, usuario_assistente):
    client.post(
        "/api/solicitacoes-cadastro",
        data={"nome": "Ana Maria Bona", "data_nascimento": "1990-01-01", "telefone": "42999990000"},
    )

    resposta = client.get("/api/solicitacoes-cadastro", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["items"][0]["nome"] == "Ana Maria Bona"


def test_listar_filtrado_por_busca(client, usuario_assistente):
    client.post(
        "/api/solicitacoes-cadastro",
        data={"nome": "Ana Maria Bona", "data_nascimento": "1990-01-01", "telefone": "42999990000"},
    )
    client.post(
        "/api/solicitacoes-cadastro",
        data={"nome": "Carlos Pereira", "data_nascimento": "1985-05-05", "telefone": "42999990000"},
    )

    resposta = client.get(
        "/api/solicitacoes-cadastro",
        params={"busca": "ana maria"},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["items"][0]["nome"] == "Ana Maria Bona"


def test_aprovar_cria_pessoa_e_marca_situacao(client, db_session, usuario_assistente):
    resposta = client.post(
        "/api/solicitacoes-cadastro",
        data={
            "nome": "Ana Maria Bona",
            "data_nascimento": "1990-01-01",
            "cpf": "12345678900",
            "telefone": "(42) 99999-0000",
        },
    )
    solicitacao_id = resposta.json()["id"]

    resposta = client.post(
        f"/api/solicitacoes-cadastro/{solicitacao_id}/aprovar",
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["situacao"] == "Aprovada"
    assert corpo["id_pessoa"] is not None
    assert corpo["id_usuario_analise"] == usuario_assistente.id

    pessoa = client.get(
        f"/api/pessoas/{corpo['id_pessoa']}", headers=cabecalho(usuario_assistente)
    ).json()
    assert pessoa["nome"] == "Ana Maria Bona"
    assert pessoa["cpf"] == "12345678900"
    assert pessoa["telefone_principal"] == "(42) 99999-0000"


def test_revogar_nao_cria_pessoa(client, usuario_assistente):
    resposta = client.post(
        "/api/solicitacoes-cadastro",
        data={"nome": "Ana Maria Bona", "data_nascimento": "1990-01-01", "telefone": "42999990000"},
    )
    solicitacao_id = resposta.json()["id"]

    resposta = client.post(
        f"/api/solicitacoes-cadastro/{solicitacao_id}/revogar",
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["situacao"] == "Revogada"
    assert corpo["id_pessoa"] is None


def test_aprovar_solicitacao_ja_analisada_retorna_409(client, usuario_assistente):
    resposta = client.post(
        "/api/solicitacoes-cadastro",
        data={"nome": "Ana Maria Bona", "data_nascimento": "1990-01-01", "telefone": "42999990000"},
    )
    solicitacao_id = resposta.json()["id"]
    client.post(
        f"/api/solicitacoes-cadastro/{solicitacao_id}/revogar",
        headers=cabecalho(usuario_assistente),
    )

    resposta = client.post(
        f"/api/solicitacoes-cadastro/{solicitacao_id}/aprovar",
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 409


def test_aprovar_solicitacao_inexistente_retorna_404(client, usuario_assistente):
    resposta = client.post(
        "/api/solicitacoes-cadastro/999/aprovar", headers=cabecalho(usuario_assistente)
    )

    assert resposta.status_code == 404


def test_criar_com_foto_invalida_retorna_400(client):
    resposta = client.post(
        "/api/solicitacoes-cadastro",
        data={"nome": "Ana Maria Bona", "data_nascimento": "1990-01-01", "telefone": "42999990000"},
        files={"arquivo": ("foto.txt", b"nao e uma imagem", "text/plain")},
    )

    assert resposta.status_code == 400


def test_obter_foto_sem_token_retorna_401(client, db_session):
    solicitacao = SolicitacaoCadastroPaciente(
        nome="Ana Maria Bona",
        data_nascimento=date(1990, 1, 1),
        situacao="Pendente",
        data_solicitacao=datetime(2026, 9, 12),
    )
    db_session.add(solicitacao)
    db_session.commit()
    db_session.refresh(solicitacao)

    resposta = client.get(f"/api/solicitacoes-cadastro/{solicitacao.id}/foto")

    assert resposta.status_code == 401


@pytest.mark.parametrize("telefone", [None, "  ", "9" * 61])
def test_criar_sem_telefone_valido_e_recusado(client, telefone):
    dados = {"nome": "Ana Maria Bona", "data_nascimento": "1990-01-01"}
    if telefone is not None:
        dados["telefone"] = telefone

    resposta = client.post("/api/solicitacoes-cadastro", data=dados)

    assert resposta.status_code == 422
    assert "telefone" in resposta.json()["detail"]


def _solicitacao(db_session, **campos) -> SolicitacaoCadastroPaciente:
    """Gravada direto no banco, como as anteriores ao telefone obrigatório."""
    solicitacao = SolicitacaoCadastroPaciente(
        **{
            "nome": "Ana Maria Bona",
            "data_nascimento": date(1990, 1, 1),
            "data_solicitacao": datetime(2026, 9, 12),
            **campos,
        }
    )
    db_session.add(solicitacao)
    db_session.commit()
    return solicitacao


@pytest.mark.parametrize("telefone", [None, " "])
def test_aprovar_solicitacao_antiga_sem_telefone_exige_contato(
    client, db_session, usuario_assistente, telefone
):
    headers = cabecalho(usuario_assistente)
    url = f"/api/solicitacoes-cadastro/{_solicitacao(db_session, telefone=telefone).id}/aprovar"

    resposta = client.post(url, headers=headers)
    assert resposta.status_code == 409
    assert "Informe um contato" in resposta.json()["detail"]
    assert client.get("/api/pessoas", headers=headers).json()["total"] == 0

    contato = {"numero": "42988880000", "nome_contato": "Filha"}
    resposta = client.post(url, json={"contato": contato}, headers=headers)
    assert resposta.status_code == 200

    pessoa_id = resposta.json()["id_pessoa"]
    contatos = client.get(f"/api/pessoas/{pessoa_id}/contatos", headers=headers).json()
    assert [(c["numero"], c["nome_contato"], c["principal"]) for c in contatos] == [
        ("42988880000", "Filha", True)
    ]


def test_filtrar_por_periodo_usa_o_dia_de_brasilia(client, db_session, usuario_assistente):
    # Gravado em UTC: 02:59 do dia 11 ainda é 23:59 do dia 10 em Brasília.
    _solicitacao(db_session, nome="Fim do dia 10", data_solicitacao=datetime(2026, 9, 11, 2, 59))
    _solicitacao(db_session, nome="Início do dia 11", data_solicitacao=datetime(2026, 9, 11, 3))

    def nomes(**params) -> list[str]:
        resposta = client.get(
            "/api/solicitacoes-cadastro", params=params, headers=cabecalho(usuario_assistente)
        )
        return [s["nome"] for s in resposta.json()["items"]]

    assert nomes(solicitacao_fim="2026-09-10") == ["Fim do dia 10"]
    assert nomes(solicitacao_inicio="2026-09-11") == ["Início do dia 11"]
    assert len(nomes(solicitacao_inicio="2026-09-10", solicitacao_fim="2026-09-11")) == 2


def test_busca_ignora_a_pontuacao_do_cpf_e_do_telefone(client, db_session, usuario_assistente):
    _solicitacao(db_session, cpf="11122233344", telefone="(42) 98888-0000")

    for busca, total in [("111.222", 1), ("4298888", 1), ("999", 0)]:
        resposta = client.get(
            "/api/solicitacoes-cadastro",
            params={"busca": busca},
            headers=cabecalho(usuario_assistente),
        )
        assert resposta.json()["total"] == total


@pytest.mark.parametrize(
    ("cpf", "status", "guardado"),
    [
        ("529.982.247-25", 201, "52998224725"),
        ("", 201, None),
        ("529.982", 422, None),
        ("não tenho", 422, None),
    ],
)
def test_cpf_do_paciente_aceita_pontuacao(client, db_session, cpf, status, guardado):
    dados = {
        "nome": "Ana",
        "data_nascimento": "1990-01-01",
        "telefone": "42999990000",
        "cpf": cpf,
    }
    resposta = client.post("/api/solicitacoes-cadastro", data=dados)
    assert resposta.status_code == status
    solicitacao = db_session.query(SolicitacaoCadastroPaciente).one_or_none()
    assert (solicitacao.cpf if solicitacao else None) == guardado
