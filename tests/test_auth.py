from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import func, select

from app.features.auth import token as token_caaf
from app.features.usuarios import service
from app.features.usuarios.models import Usuario
from tests.caaf import cabecalho, cabecalho_token


def _total(db) -> int:
    return db.scalar(select(func.count()).select_from(Usuario))


def test_sem_token_retorna_401(client):
    assert client.get("/api/auth/eu").status_code == 401


@pytest.mark.parametrize("perfil", ["geral", "assistente_social"])
def test_primeiro_acesso_cria_linha_local_so_com_o_nome(client, db_session, perfil):
    resposta = client.get("/api/auth/eu", headers=cabecalho_token(setores={"abrigo": perfil}))

    assert resposta.status_code == 200
    usuario = db_session.scalar(select(Usuario).where(Usuario.caaf_id == 7))
    assert resposta.json() == {"id": usuario.id, "nome": "Bia", "perfil": perfil}
    assert (usuario.login, usuario.perfil, usuario.senha, usuario.senha_hash) == (None,) * 4


def test_acessos_seguintes_usam_a_mesma_linha_e_atualizam_o_nome(client, db_session):
    primeiro = client.get("/api/auth/eu", headers=cabecalho_token()).json()
    segundo = client.get("/api/auth/eu", headers=cabecalho_token(nome="Bia Souza")).json()

    assert segundo == {**primeiro, "nome": "Bia Souza"}
    assert _total(db_session) == 1


def test_nome_ou_id_igual_ao_de_usuario_antigo_nao_vincula(client, db_session, usuario_legado):
    corpo = client.get(
        "/api/auth/eu",
        headers=cabecalho_token(sub=str(usuario_legado.id), nome=usuario_legado.nome),
    ).json()

    assert corpo["id"] != usuario_legado.id
    db_session.refresh(usuario_legado)
    assert usuario_legado.caaf_id is None
    assert _total(db_session) == 2


def test_criacao_simultanea_usa_a_linha_que_chegou_antes(db_session, usuario_geral, monkeypatch):
    original = service._por_caaf_id
    respostas = iter([None])  # a primeira busca acontece antes de a outra chamada gravar
    monkeypatch.setattr(service, "_por_caaf_id", lambda *a: next(respostas, original(*a)))

    usuario = service.obter_ou_criar(db_session, usuario_geral.caaf_id, usuario_geral.nome)

    assert usuario.id == usuario_geral.id
    assert _total(db_session) == 1


@pytest.mark.parametrize("setores", [{}, {"central": "gerente"}, {"abrigo": "Geral"}])
def test_sem_perfil_no_abrigo_retorna_403_e_nao_cria_usuario(client, db_session, setores):
    resposta = client.get("/api/auth/eu", headers=cabecalho_token(setores=setores))

    assert resposta.status_code == 403
    assert _total(db_session) == 0


@pytest.mark.parametrize(
    "mudancas",
    [
        {"exp": datetime.now(UTC) - timedelta(minutes=1)},
        {"iss": "outro"},
        {"sub": "abc"},
        {"chave": Ed25519PrivateKey.generate()},
    ],
    ids=["vencido", "outro emissor", "sub inválido", "outra chave"],
)
def test_token_invalido_retorna_401(client, mudancas):
    assert client.get("/api/auth/eu", headers=cabecalho_token(**mudancas)).status_code == 401


def test_token_do_login_antigo_retorna_401(client, usuario_legado):
    token = jwt.encode({"sub": str(usuario_legado.id)}, "x" * 32, algorithm="HS256")
    resposta = client.get("/api/auth/eu", headers={"Authorization": f"Bearer {token}"})

    assert resposta.status_code == 401


def test_caaf_fora_do_ar_retorna_503(client, monkeypatch):
    def falhar(_):
        raise jwt.PyJWKClientConnectionError("sem conexão")

    monkeypatch.setattr(token_caaf._chaves, "get_signing_key_from_jwt", falhar)

    assert client.get("/api/auth/eu", headers=cabecalho_token()).status_code == 503


def test_perfil_vale_o_do_token_e_nao_o_do_banco(client, db_session, usuario_assistente):
    headers = cabecalho_token(sub=str(usuario_assistente.caaf_id), setores={"abrigo": "geral"})

    resposta = client.get("/api/pessoas/1/avaliacoes-sociais", headers=headers)

    assert resposta.status_code == 403


def test_login_proprio_nao_existe_mais(client):
    resposta = client.post("/api/auth/login", json={"usuario": "joana", "senha": "123456"})

    assert resposta.status_code in (404, 405)


def test_config_publica_diz_onde_fica_o_caaf(client):
    assert client.get("/api/config").json() == {"url_caaf": "https://caaf.teste"}


def test_quem_ja_tem_linha_local_recebe_o_id_dela(client, usuario_geral):
    corpo = client.get("/api/auth/eu", headers=cabecalho(usuario_geral)).json()

    assert corpo["id"] == usuario_geral.id
