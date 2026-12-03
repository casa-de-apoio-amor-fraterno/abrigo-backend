import pytest

from app.core.security import hash_senha, verificar_senha
from app.core.senha import SenhaFraca, validar_senha_forte
from app.features.usuarios.models import Usuario


def _login(client, usuario, senha):
    resposta = client.post("/api/auth/login", json={"usuario": usuario, "senha": senha})
    assert resposta.status_code == 200
    return resposta.json()


def _auth(sessao):
    return {"Authorization": f"Bearer {sessao['token']}"}


@pytest.fixture()
def admin(db_session) -> Usuario:
    usuario = Usuario(login="admin", nome="Admin", perfil="Administrador", senha_hash=hash_senha("Segura2026x"))
    db_session.add(usuario)
    db_session.commit()
    db_session.refresh(usuario)
    return usuario


@pytest.fixture()
def usuario_a_trocar(db_session) -> Usuario:
    usuario = Usuario(
        login="maria", nome="Maria", perfil="Geral", senha_hash=hash_senha("maria123"), trocar_senha=True
    )
    db_session.add(usuario)
    db_session.commit()
    db_session.refresh(usuario)
    return usuario


@pytest.mark.parametrize(
    "senha",
    ["curta1", "somenteletras", "123456789", "aaaaaaa1", "abc12345", "SENHA123", "joana2026"],
)
def test_senhas_fracas_sao_recusadas(senha):
    with pytest.raises(SenhaFraca):
        validar_senha_forte(senha, "joana")


def test_senha_forte_e_aceita():
    validar_senha_forte("Cafe-com-Leite9", "joana")


def test_login_informa_troca_obrigatoria(client, usuario_a_trocar):
    sessao = _login(client, "maria", "maria123")
    assert sessao["trocar_senha"] is True


def test_usuario_com_troca_pendente_nao_acessa_o_sistema(client, usuario_a_trocar):
    sessao = _login(client, "maria", "maria123")

    resposta = client.get("/api/hospitais", headers=_auth(sessao))

    assert resposta.status_code == 403
    assert resposta.json()["detail"] == "Troca de senha obrigatória"


def test_alterar_senha_libera_o_acesso(client, db_session, usuario_a_trocar):
    sessao = _login(client, "maria", "maria123")

    resposta = client.post(
        "/api/auth/alterar-senha",
        json={"senha_atual": "maria123", "nova_senha": "Nova-Senha-77"},
        headers=_auth(sessao),
    )

    assert resposta.status_code == 204
    assert client.get("/api/hospitais", headers=_auth(sessao)).status_code == 200
    db_session.refresh(usuario_a_trocar)
    assert usuario_a_trocar.trocar_senha is False
    assert verificar_senha("Nova-Senha-77", usuario_a_trocar.senha_hash)
    assert _login(client, "maria", "Nova-Senha-77")["trocar_senha"] is False


def test_alterar_senha_exige_senha_atual_correta(client, usuario_a_trocar):
    sessao = _login(client, "maria", "maria123")

    resposta = client.post(
        "/api/auth/alterar-senha",
        json={"senha_atual": "errada", "nova_senha": "Nova-Senha-77"},
        headers=_auth(sessao),
    )

    assert resposta.status_code == 400


def test_alterar_senha_recusa_senha_fraca_e_repetida(client, usuario_a_trocar):
    sessao = _login(client, "maria", "maria123")

    fraca = client.post(
        "/api/auth/alterar-senha",
        json={"senha_atual": "maria123", "nova_senha": "12345678"},
        headers=_auth(sessao),
    )
    repetida = client.post(
        "/api/auth/alterar-senha",
        json={"senha_atual": "maria123", "nova_senha": "maria123"},
        headers=_auth(sessao),
    )

    assert fraca.status_code == 422
    assert repetida.status_code == 422


def test_usuario_legado_em_texto_plano_tambem_troca(client, db_session):
    legado = Usuario(login="cinthia", nome="Cinthia", perfil="Geral", senha="cinthia", trocar_senha=True)
    db_session.add(legado)
    db_session.commit()
    sessao = _login(client, "cinthia", "cinthia")

    resposta = client.post(
        "/api/auth/alterar-senha",
        json={"senha_atual": "cinthia", "nova_senha": "Outra-Senha-12"},
        headers=_auth(sessao),
    )

    assert resposta.status_code == 204


def test_painel_de_usuarios_so_para_administrador(client, usuario_migrado):
    sessao = _login(client, "carlos", "abc12345")

    assert client.get("/api/usuarios", headers=_auth(sessao)).status_code == 403


def test_admin_cria_usuario_que_precisa_trocar_a_senha(client, admin):
    sessao = _login(client, "admin", "Segura2026x")

    resposta = client.post(
        "/api/usuarios",
        json={"login": "novo", "nome": "Novo", "perfil": "Geral", "senha": "Provisoria-55"},
        headers=_auth(sessao),
    )

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["trocar_senha"] is True
    assert "senha" not in corpo and "senha_hash" not in corpo
    assert _login(client, "novo", "Provisoria-55")["trocar_senha"] is True


def test_admin_nao_cria_usuario_com_senha_fraca_ou_login_repetido(client, admin):
    sessao = _login(client, "admin", "Segura2026x")
    base = {"login": "novo", "nome": "Novo", "perfil": "Geral"}

    fraca = client.post("/api/usuarios", json={**base, "senha": "12345678"}, headers=_auth(sessao))
    repetido = client.post(
        "/api/usuarios", json={**base, "login": "ADMIN", "senha": "Provisoria-55"}, headers=_auth(sessao)
    )
    perfil = client.post(
        "/api/usuarios", json={**base, "perfil": "Dono", "senha": "Provisoria-55"}, headers=_auth(sessao)
    )

    assert fraca.status_code == 422
    assert repetido.status_code == 409
    assert perfil.status_code == 422


def test_admin_redefine_senha_e_usuario_volta_a_trocar(client, db_session, admin, usuario_migrado):
    sessao = _login(client, "admin", "Segura2026x")

    resposta = client.post(
        f"/api/usuarios/{usuario_migrado.id}/redefinir-senha",
        json={"nova_senha": "Temporaria-88"},
        headers=_auth(sessao),
    )

    assert resposta.status_code == 204
    assert _login(client, "carlos", "Temporaria-88")["trocar_senha"] is True
    fraca = client.post(
        f"/api/usuarios/{usuario_migrado.id}/redefinir-senha",
        json={"nova_senha": "carlos123"},
        headers=_auth(sessao),
    )
    assert fraca.status_code == 422


def test_admin_nao_pode_desativar_a_si_mesmo(client, admin):
    sessao = _login(client, "admin", "Segura2026x")

    resposta = client.put(
        f"/api/usuarios/{admin.id}",
        json={"nome": "Admin", "perfil": "Administrador", "ativo": False},
        headers=_auth(sessao),
    )

    assert resposta.status_code == 422


def test_admin_desativa_outro_usuario(client, admin, usuario_migrado):
    sessao = _login(client, "admin", "Segura2026x")

    resposta = client.put(
        f"/api/usuarios/{usuario_migrado.id}",
        json={"nome": "Carlos", "perfil": "Geral", "ativo": False},
        headers=_auth(sessao),
    )

    assert resposta.status_code == 200
    assert resposta.json()["ativo"] is False
    assert client.post("/api/auth/login", json={"usuario": "carlos", "senha": "abc12345"}).status_code == 401
