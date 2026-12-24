"""Ligação da pessoa atendida com o cadastro único do CAAF."""

from datetime import date, datetime

import httpx
import pytest

from app.features.pessoas.models import Pessoa, PessoaContato
from app.features.solicitacoes_cadastro.models import (
    SituacaoSolicitacaoCadastro,
    SolicitacaoCadastroPaciente,
)
from tests.caaf import cabecalho_token

URL = "/api/pessoas"
CPF, OUTRO_CPF = "52998224725", "11144477735"  # inventados
CPF_INVALIDO = "12345678900"
ANA = {
    "nome": "Ana Teste",
    "data_nascimento": "1990-01-01",
    "cpf": CPF,
    "profissao": "Costureira",
    "contatos": [{"numero": "41999990001"}],
}


@pytest.fixture()
def api(client):
    client.headers.update(cabecalho_token())
    return client


def _antiga(db, nome="Ana Teste", cpf=CPF, **campos) -> Pessoa:
    """Cadastro de antes da ligação."""
    pessoa = Pessoa(
        nome=nome,
        cpf=cpf,
        data_nascimento=date(1990, 1, 1),
        contatos=[PessoaContato(numero="41999990001")],
        **campos,
    )
    db.add(pessoa)
    db.commit()
    return pessoa


def _guardado(db, id_: int) -> tuple:
    db.expire_all()
    p = db.get(Pessoa, id_)
    return p.caaf_id, p.nome, p.cpf


def _corpo(**mudancas) -> dict:
    return {k: v for k, v in ANA.items() if k != "contatos"} | mudancas


def test_cadastra_no_caaf_so_a_identidade(api, pessoas_caaf, db_session):
    r = api.post(URL, json=ANA)
    assert r.status_code == 201
    assert "caaf_id" not in r.json()
    [pessoa] = pessoas_caaf.pessoas.values()
    assert _guardado(db_session, r.json()["id"]) == (pessoa["id"], "Ana Teste", CPF)
    assert set(pessoas_caaf.chamadas[0][1]) == {"tipo", "nome", "documento", "nome_conferido"}


def test_so_chama_o_caaf_quando_nome_ou_cpf_mudam(api, pessoas_caaf):
    id_ = api.post(URL, json=ANA).json()["id"]
    pessoas_caaf.chamadas.clear()
    r = api.put(f"{URL}/{id_}", json=_corpo(profissao="Cozinheira"))
    assert (r.status_code, r.json()["profissao"]) == (200, "Cozinheira")
    assert pessoas_caaf.chamadas == []
    assert api.put(f"{URL}/{id_}", json=_corpo(nome="Ana Souza")).status_code == 200
    assert [m for m, _ in pessoas_caaf.chamadas] == ["PUT"]


def test_nome_diferente_pede_conferencia_e_vale_o_do_caaf(api, pessoas_caaf, db_session):
    id_caaf = pessoas_caaf.cadastrar_em_outro_setor("Ana Maria Teste", CPF)
    r = api.post(URL, json=ANA)
    assert (r.status_code, r.json()) == (
        409,
        {
            "codigo": "nome_diferente",
            "detail": "O nome não confere com este CPF. Confira os dois.",
        },
    )
    assert db_session.query(Pessoa).count() == 0
    r = api.post(URL, json={**ANA, "confirmar_nome_diferente": True})
    assert (r.status_code, r.json()["nome"]) == (201, "Ana Maria Teste")
    assert _guardado(db_session, r.json()["id"]) == (id_caaf, "Ana Maria Teste", CPF)


@pytest.mark.parametrize(
    ("falha", "status"),
    [
        (httpx.ConnectError("x"), 503),
        (httpx.Response(500), 503),
        (httpx.Response(200, text="<html>"), 503),
        (httpx.Response(401), 401),
        (httpx.Response(403), 403),
        (httpx.Response(422), 422),
    ],
)
def test_sem_o_caaf_nada_e_salvo(api, pessoas_caaf, db_session, falha, status):
    pessoas_caaf.falha = falha
    r = api.post(URL, json=ANA)
    assert r.status_code == status
    assert CPF not in r.text
    assert db_session.query(Pessoa).count() == 0
    assert db_session.query(PessoaContato).count() == 0

    id_ = api.post(URL, json=ANA).json()["id"]
    pessoas_caaf.falha = falha
    r = api.put(f"{URL}/{id_}", json=_corpo(nome="Outro Nome", profissao="Cozinheira"))
    assert r.status_code == status
    assert _guardado(db_session, id_)[1] == "Ana Teste"
    assert db_session.get(Pessoa, id_).profissao == "Costureira"


def test_resposta_perdida_nao_trava_a_segunda_tentativa(api, pessoas_caaf, db_session):
    pessoas_caaf.perdida = True
    assert api.post(URL, json=ANA).status_code == 503
    r = api.post(URL, json=ANA)
    assert r.status_code == 201
    assert len(pessoas_caaf.pessoas) == 1

    outra = pessoas_caaf.cadastrar_em_outro_setor("Ana Teste", OUTRO_CPF)
    url, corpo = f"{URL}/{r.json()['id']}", _corpo(cpf=OUTRO_CPF)
    pessoas_caaf.perdida = True
    assert api.put(url, json=corpo).status_code == 503
    assert api.put(url, json=corpo).status_code == 200
    assert _guardado(db_session, r.json()["id"]) == (outra, "Ana Teste", OUTRO_CPF)


def test_cpf_novo_repetido_ou_invalido_e_recusado(api, pessoas_caaf):
    api.post(URL, json=ANA)
    id_ = api.post(URL, json={**ANA, "cpf": None}).json()["id"]
    pessoas_caaf.chamadas.clear()
    for cpf, status in ((CPF, 409), (CPF_INVALIDO, 422)):
        assert api.post(URL, json={**ANA, "cpf": cpf}).status_code == status
        assert api.put(f"{URL}/{id_}", json=_corpo(cpf=cpf)).status_code == status
    assert pessoas_caaf.chamadas == []


def test_cadastro_antigo_e_ligado_ao_ser_salvo(api, pessoas_caaf, db_session):
    antiga = _antiga(db_session)
    assert api.put(f"{URL}/{antiga.id}", json=_corpo()).status_code == 200
    [id_caaf] = pessoas_caaf.pessoas
    assert _guardado(db_session, antiga.id)[0] == id_caaf


def test_antigo_com_cpf_invalido_salva_sem_ligar_ate_corrigir(api, pessoas_caaf, db_session):
    antiga = _antiga(db_session, cpf=CPF_INVALIDO)
    url = f"{URL}/{antiga.id}"
    assert api.put(url, json=_corpo(cpf=CPF_INVALIDO, nome="Ana Souza")).status_code == 200
    assert _guardado(db_session, antiga.id) == (None, "Ana Souza", CPF_INVALIDO)
    assert pessoas_caaf.chamadas == []
    assert api.put(url, json=_corpo()).status_code == 200
    assert _guardado(db_session, antiga.id)[0] is not None


def test_antigos_com_o_mesmo_cpf_so_ligam_quando_sobra_um(api, pessoas_caaf, db_session):
    uma, outra = _antiga(db_session).id, _antiga(db_session, nome="José Teste").id
    assert api.put(f"{URL}/{uma}", json=_corpo()).status_code == 200
    assert _guardado(db_session, uma)[0] is None
    assert pessoas_caaf.chamadas == []
    assert api.delete(f"{URL}/{outra}").status_code == 204
    assert api.put(f"{URL}/{uma}", json=_corpo()).status_code == 200
    assert _guardado(db_session, uma)[0] is not None


def test_ficha_ligada_com_outra_antiga_em_dobro_ainda_corrige_o_nome(api, pessoas_caaf, db_session):
    ligada = api.post(URL, json=ANA).json()["id"]
    _antiga(db_session)
    assert api.put(f"{URL}/{ligada}", json=_corpo(nome="Ana Souza")).status_code == 200
    assert [p["nome"] for p in pessoas_caaf.pessoas.values()] == ["Ana Souza"]


def test_ficha_desativada_passa_a_ligacao_para_a_nova(api, db_session):
    velha = api.post(URL, json=ANA).json()["id"]
    id_caaf = _guardado(db_session, velha)[0]
    api.delete(f"{URL}/{velha}")
    nova = api.post(URL, json=ANA)
    assert nova.status_code == 201
    assert _guardado(db_session, nova.json()["id"])[0] == id_caaf
    assert _guardado(db_session, velha) == (None, "Ana Teste", CPF)


def test_abrir_a_ficha_traz_o_nome_corrigido_em_outro_setor(api, pessoas_caaf, db_session):
    id_ = api.post(URL, json=ANA).json()["id"]
    [pessoa] = pessoas_caaf.pessoas.values()
    pessoa["nome"] = "Ana Corrigida"
    assert api.get(f"{URL}/{id_}").json()["nome"] == "Ana Corrigida"
    assert _guardado(db_session, id_)[1] == "Ana Corrigida"


@pytest.mark.parametrize("falha", [httpx.ConnectError("x"), httpx.Response(404)])
def test_a_ficha_abre_mesmo_sem_o_caaf(api, pessoas_caaf, falha):
    id_ = api.post(URL, json=ANA).json()["id"]
    pessoas_caaf.falha = falha
    r = api.get(f"{URL}/{id_}")
    assert (r.status_code, r.json()["nome"]) == (200, "Ana Teste")


def _solicitacao(db, cpf=CPF) -> str:
    s = SolicitacaoCadastroPaciente(
        nome="Ana Teste",
        data_nascimento=date(1990, 1, 1),
        cpf=cpf,
        telefone="41999990001",
        situacao=SituacaoSolicitacaoCadastro.PENDENTE,
        data_solicitacao=datetime(2026, 12, 1),
    )
    db.add(s)
    db.commit()
    return f"/api/solicitacoes-cadastro/{s.id}/aprovar"


def test_aprovar_solicitacao_liga_ao_caaf(api, pessoas_caaf, db_session):
    id_caaf = pessoas_caaf.cadastrar_em_outro_setor("Ana Maria Teste", CPF)
    url = _solicitacao(db_session)
    r = api.post(url)
    assert (r.status_code, r.json()["codigo"]) == (409, "nome_diferente")
    assert db_session.query(Pessoa).count() == 0
    s = db_session.query(SolicitacaoCadastroPaciente).one()
    assert s.situacao == SituacaoSolicitacaoCadastro.PENDENTE
    r = api.post(url, json={"confirmar_nome_diferente": True})
    assert r.status_code == 200
    assert _guardado(db_session, r.json()["id_pessoa"]) == (id_caaf, "Ana Maria Teste", CPF)
    # Quem já tem ficha não ganha outra.
    r = api.post(_solicitacao(db_session))
    assert (r.status_code, r.json()["detail"]) == (409, "Já existe uma pessoa com este CPF")


def test_aprovar_solicitacao_antiga_com_cpf_invalido(api, pessoas_caaf, db_session):
    r = api.post(_solicitacao(db_session, CPF_INVALIDO))
    assert r.status_code == 200
    assert _guardado(db_session, r.json()["id_pessoa"]) == (None, "Ana Teste", CPF_INVALIDO)
    assert pessoas_caaf.chamadas == []


def test_filtro_conferir_cpf(api, db_session):
    _antiga(db_session, "Ana Certa", OUTRO_CPF)
    _antiga(db_session, "Bia Sem CPF", None)
    _antiga(db_session, "Zeca Repetido", CPF)
    _antiga(db_session, "Davi Inválido", CPF_INVALIDO)
    repetida = _antiga(db_session, "Caio Repetido", CPF).id
    # Ficha desativada não conta como repetida.
    _antiga(db_session, "Eva Desativada", OUTRO_CPF, ativo=False)

    def conferir(**params):
        corpo = api.get(URL, params={"conferir_cpf": True, **params}).json()
        return corpo["total"], [(p["nome"], p["problema_cpf"]) for p in corpo["items"]]

    assert conferir() == (
        3,
        [
            ("Davi Inválido", "invalido"),
            ("Caio Repetido", "repetido"),
            ("Zeca Repetido", "repetido"),
        ],
    )
    # A busca não faz a repetida deixar de ser repetida.
    assert conferir(busca="Zeca") == (1, [("Zeca Repetido", "repetido")])
    assert {p["problema_cpf"] for p in api.get(URL).json()["items"]} == {None}

    # Corrigido o CPF de uma, as duas saem da lista.
    assert api.put(f"{URL}/{repetida}", json=_corpo(cpf=None)).status_code == 200
    assert conferir() == (1, [("Davi Inválido", "invalido")])
