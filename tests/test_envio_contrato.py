import logging
import re
from datetime import date

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import Settings, settings
from app.features.emprestimos import envio_contrato
from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.materiais.models import Material
from tests.caaf import cabecalho
from tests.smtp_falso import ServidorFalso
from tests.test_emprestimo_contrato import _assinatura_base64, _criar_emprestimo

ASSINANTE = "maria@exemplo.org"
DIRETORIA = ["presidencia@exemplo.org", "gerencia@exemplo.org"]


@pytest.fixture()
def smtp(monkeypatch):
    with ServidorFalso() as servidor:
        monkeypatch.setattr(settings, "smtp_servidor", "127.0.0.1")
        monkeypatch.setattr(settings, "smtp_porta", servidor.porta)
        monkeypatch.setattr(settings, "smtp_seguranca", "nenhuma")
        monkeypatch.setattr(settings, "email_remetente", "abrigo@exemplo.org")
        yield servidor


@pytest.fixture()
def cenario(client, db_session):
    emprestimo, usuario = _criar_emprestimo(db_session)
    headers = cabecalho(usuario)
    client.put("/api/parametros", json={"emails_diretoria": DIRETORIA}, headers=headers)
    return f"/api/emprestimos/{emprestimo.id}", headers


def _assinar(client, url, headers, **campos):
    return client.post(
        f"{url}/contrato",
        json={"assinatura_png_base64": _assinatura_base64(), **campos},
        headers=headers,
    )


def _contrato(client, url, headers) -> dict:
    return client.get(f"{url}/contratos", headers=headers).json()[-1]


def _historico(client, url, headers) -> list[dict]:
    linhas = client.get(f"{url}/historico", headers=headers).json()
    return [h for h in linhas if h["tipo"].startswith("E-mail")]


def test_assinatura_envia_uma_mensagem_para_cada_endereco(client, smtp, cenario):
    url, headers = cenario

    resposta = _assinar(client, url, headers, email=ASSINANTE)

    assert resposta.status_code == 201
    assert resposta.json()["envio_assinante"] == "Enviando"
    assert [destino for destino, _ in smtp.recebidas] == [ASSINANTE, *DIRETORIA]
    pdf = client.get(f"{url}/contratos/{resposta.json()['id']}/pdf", headers=headers).content
    for destino, mensagem in smtp.recebidas:
        # Ninguém vê o endereço de outra pessoa.
        assert mensagem["To"] == destino
        assert mensagem["Cc"] is None
        inteira = mensagem.as_string()
        assert not any(e in inteira for e in [ASSINANTE, *DIRETORIA] if e != destino)
        (anexo,) = mensagem.iter_attachments()
        assert anexo.get_content() == pdf

    contrato = _contrato(client, url, headers)
    assert (contrato["envio_assinante"], contrato["envio_diretoria"]) == ("Enviado", "Enviado")
    historico = _historico(client, url, headers)
    assert [h["tipo"] for h in historico] == ["E-mail enviado"] * 2
    assert "@" not in str([h["observacao"] for h in historico])


def test_link_e_renovacao_tambem_enviam(client, smtp, cenario):
    url, headers = cenario
    token = client.post(f"{url}/links-assinatura", headers=headers).json()["token"]
    corpo = {
        "cpf_final": "3344",
        "assinatura_png_base64": _assinatura_base64(),
        "email": ASSINANTE,
    }
    assert client.post(f"/api/assinatura/{token}/assinar", json=corpo).status_code == 201
    assert len(smtp.recebidas) == 3

    assert _assinar(client, url, headers, tipo="Renovação").status_code == 201
    assert len(smtp.recebidas) == 6
    assert "termo de renovação" in smtp.recebidas[-1][1]["Subject"]


def test_html_e_texto_trazem_o_mesmo_resumo(client, smtp, cenario, db_session):
    url, headers = cenario
    emprestimo = db_session.scalar(select(Emprestimo))
    emprestimo.numero_contrato = "7/2026 <b>"
    emprestimo.data_devolucao = date(2026, 3, 9)
    id_material = db_session.scalar(select(Material.id))
    db_session.add(
        EmprestimoItem(id_emprestimo=emprestimo.id, id_material=id_material, situacao="Pendente")
    )
    db_session.commit()
    contrato = _assinar(client, url, headers, email=ASSINANTE).json()

    para_quem_assinou, para_a_diretoria = (m for _, m in smtp.recebidas[:2])
    texto = para_quem_assinou.get_body(("plain",)).get_content()
    parte_html = para_quem_assinou.get_body(("related",))
    pagina = para_quem_assinou.get_body(("html",)).get_content()
    for trecho in ("Olá, Maria da Silva!", "Cadeira de rodas", "09/03/2026", "3522-7765"):
        assert trecho in texto
        assert trecho in pagina
    # Texto digitado não vira HTML, e nenhum campo do molde sobra.
    assert "7/2026 <b>" in texto
    assert "7/2026 &lt;b&gt;" in pagina
    assert "$" not in pagina
    assert "linha -->" not in pagina
    # A imagem vai dentro da mensagem: abrir o e-mail não chama nenhum site.
    (imagem,) = parte_html.iter_attachments()
    assert imagem["Content-ID"] == "<cabecalho>"
    assert 'src="cid:cabecalho"' in pagina
    assert not re.search(r"(src|href)=\"https?:|@import|url\(", pagina)
    assert "Assinado por: Maria da Silva" in para_a_diretoria.get_body(("plain",)).get_content()

    client.post(
        f"{url}/contratos/{contrato['id']}/reenviar",
        json={"destino": "assinante"},
        headers=headers,
    )
    reenviado = smtp.recebidas[-1][1].get_body(("plain",)).get_content()
    assert "7/2026" in reenviado
    assert "Devolver até" not in reenviado


def test_sem_email_de_quem_assina_vai_so_para_a_diretoria(client, smtp, cenario):
    url, headers = cenario
    _assinar(client, url, headers)

    assert [destino for destino, _ in smtp.recebidas] == DIRETORIA
    assert _contrato(client, url, headers)["envio_assinante"] is None


def test_servidor_fora_do_ar_nao_desfaz_a_assinatura(client, smtp, cenario, monkeypatch, caplog):
    url, headers = cenario
    porta = smtp.porta
    monkeypatch.setattr(settings, "smtp_porta", 9)

    with caplog.at_level(logging.INFO):
        assert _assinar(client, url, headers, email=ASSINANTE).status_code == 201

    contrato = _contrato(client, url, headers)
    assert (contrato["envio_assinante"], contrato["envio_diretoria"]) == ("Falhou", "Falhou")
    assert [h["tipo"] for h in _historico(client, url, headers)] == ["E-mail não enviado"] * 2
    assert "exemplo.org" not in caplog.text

    monkeypatch.setattr(settings, "smtp_porta", porta)
    reenvio = client.post(
        f"{url}/contratos/{contrato['id']}/reenviar", json={"destino": "assinante"}, headers=headers
    )
    assert reenvio.status_code == 200
    assert reenvio.json()["envio_assinante"] == "Enviado"
    assert reenvio.json()["envio_diretoria"] == "Falhou"
    assert [destino for destino, _ in smtp.recebidas] == [ASSINANTE]


def test_endereco_recusado_nao_atrapalha_os_outros(client, smtp, cenario):
    url, headers = cenario
    smtp.recusar.add(DIRETORIA[0])
    _assinar(client, url, headers, email=ASSINANTE)

    assert [destino for destino, _ in smtp.recebidas] == [ASSINANTE, DIRETORIA[1]]
    contrato = _contrato(client, url, headers)
    assert (contrato["envio_assinante"], contrato["envio_diretoria"]) == ("Enviado", "Falhou")
    falha = _historico(client, url, headers)[0]["observacao"]
    assert "recusou o endereço" in falha
    assert "1 de 2" in falha


@pytest.mark.parametrize("onde", ["emails_diretoria", "_mensagem"])
def test_erro_inesperado_nao_derruba_a_assinatura(client, smtp, cenario, monkeypatch, onde):
    url, headers = cenario

    def quebrar(*_):
        raise RuntimeError("inesperado")

    monkeypatch.setattr(envio_contrato, onde, quebrar)

    assert _assinar(client, url, headers, email=ASSINANTE).status_code == 201
    assert _contrato(client, url, headers)["envio_assinante"] != "Enviado"


def test_envio_desligado_assina_e_avisa(client, cenario):
    url, headers = cenario

    assert client.get("/api/emprestimos/envio-email", headers=headers).json() == {
        "configurado": False,
        "tem_diretoria": True,
    }
    resposta = _assinar(client, url, headers, email=ASSINANTE)
    assert resposta.status_code == 201
    assert resposta.json()["envio_assinante"] is None
    reenvio = client.post(
        f"{url}/contratos/{resposta.json()['id']}/reenviar",
        json={"destino": "diretoria"},
        headers=headers,
    )
    assert reenvio.status_code == 409


def test_reenviar_confere_login_contrato_e_endereco(client, smtp, cenario):
    url, headers = cenario
    contrato = _assinar(client, url, headers).json()
    corpo = {"destino": "assinante"}
    rota = f"{url}/contratos/{contrato['id']}/reenviar"

    assert client.post(rota, json=corpo).status_code == 401
    assert client.post(rota, json=corpo, headers=headers).status_code == 409
    outro = f"/api/emprestimos/999/contratos/{contrato['id']}/reenviar"
    assert client.post(outro, json=corpo, headers=headers).status_code == 404


def test_parametros_so_para_o_perfil_geral(client, usuario_geral, usuario_assistente):
    corpo = {"emails_diretoria": [" A@exemplo.org ", "a@exemplo.org", "b@exemplo.org"]}

    assert client.get("/api/parametros").status_code == 401
    assert client.put("/api/parametros", json=corpo).status_code == 401
    assistente = cabecalho(usuario_assistente)
    assert client.get("/api/parametros", headers=assistente).status_code == 403
    assert client.put("/api/parametros", json=corpo, headers=assistente).status_code == 403

    geral = cabecalho(usuario_geral)
    vazio = client.get("/api/parametros", headers=geral).json()
    assert vazio["emails_diretoria"] == []
    assert vazio["envio_configurado"] is False
    salvo = client.put("/api/parametros", json=corpo, headers=geral)
    assert salvo.status_code == 200
    assert salvo.json()["emails_diretoria"] == ["A@exemplo.org", "b@exemplo.org"]
    assert salvo.json()["atualizado_por"] == "Carlos Coordenador"
    assert client.get("/api/parametros", headers=geral).json() == salvo.json()


@pytest.mark.parametrize(
    "email", ["", "sem-arroba", "a@b", "a@x.org\nBcc: b@x.org", "a@x.org,b@x.org"]
)
def test_parametros_recusa_email_invalido(client, usuario_geral, email):
    resposta = client.put(
        "/api/parametros", json={"emails_diretoria": [email]}, headers=cabecalho(usuario_geral)
    )
    assert resposta.status_code == 422


def _config(**campos) -> Settings:
    obrigatorios = {"url_caaf": "https://caaf.teste", "caaf_jwks_url": "http://caaf.teste/jwks"}
    return Settings(_env_file=None, **obrigatorios, **campos)


def test_configuracao_de_email(monkeypatch):
    for campo in Settings.model_fields:
        if campo.startswith(("smtp", "email")):
            monkeypatch.delenv(campo.upper(), raising=False)
    vazia = _config(smtp_servidor="", smtp_porta="", smtp_seguranca="", email_remetente="")
    assert (vazia.smtp_porta, vazia.smtp_seguranca) == (587, "starttls")
    assert not vazia.email_configurado

    completa = {"smtp_servidor": "smtp.exemplo.org", "email_remetente": "a@exemplo.org"}
    assert _config(**completa).email_configurado
    # Falta a senha, ou ela iria sem criptografia.
    assert not _config(**completa, smtp_usuario="a").email_configurado
    aberta = _config(**completa, smtp_usuario="a", smtp_senha="x", smtp_seguranca="nenhuma")
    assert not aberta.email_configurado
    com_senha = _config(**completa, smtp_usuario="a", smtp_senha=SecretStr("segredo"))
    assert com_senha.email_configurado
    assert "segredo" not in repr(com_senha)
