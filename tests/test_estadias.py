from datetime import date, datetime

import pytest

from app.features.estadias.models import (
    Estadia,
    EstadiaAcompanhante,
    SituacaoEstadia,
    TipoPessoaEstadia,
)
from app.features.pessoas.models import Pessoa
from app.features.quartos.models import Quarto
from app.features.usuarios.models import Usuario
from tests.caaf import cabecalho

pytestmark = pytest.mark.usefixtures("hoje_fixo")


def _criar_dependencias(db_session) -> dict:
    pessoa = Pessoa(nome="Maria da Silva", data_nascimento=date(1990, 1, 1), data_cadastro=date.today())
    quarto = Quarto(numero="11", leito=4)
    usuario = Usuario(caaf_id=101, nome="Joana", perfil="geral")
    db_session.add_all([pessoa, quarto, usuario])
    db_session.commit()
    db_session.refresh(pessoa)
    db_session.refresh(quarto)
    db_session.refresh(usuario)
    return {"pessoa": pessoa, "quarto": quarto, "usuario": usuario}


def test_listar_exige_login(client):
    resposta = client.get("/api/estadias")

    assert resposta.status_code == 401


def test_listar_vazio(client, usuario_assistente):
    resposta = client.get("/api/estadias", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 200
    assert resposta.json() == {"items": [], "total": 0}


def test_criar_e_buscar_estadia(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])

    resposta = client.post(
        "/api/estadias",
        json={
            "id_pessoa": deps["pessoa"].id,
            "id_quarto": deps["quarto"].id,
            "id_usuario": deps["usuario"].id,
            "data_entrada": "2026-01-10T00:00:00",
            "situacao": "Em acompanhamento",
        },
        headers=headers,
    )
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["tipo_pessoa"] == "Paciente"
    estadia_id = corpo["id"]

    resposta = client.get(f"/api/estadias/{estadia_id}", headers=headers)
    assert resposta.status_code == 200
    assert resposta.json()["situacao"] == "Em acompanhamento"


def test_criar_estadia_com_acompanhantes_aninhados(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante = Pessoa(
        nome="José da Silva", data_nascimento=date(1988, 5, 20), data_cadastro=date.today()
    )
    db_session.add(acompanhante)
    db_session.commit()
    db_session.refresh(acompanhante)

    resposta = client.post(
        "/api/estadias",
        json={
            "id_pessoa": deps["pessoa"].id,
            "id_quarto": deps["quarto"].id,
            "id_usuario": deps["usuario"].id,
            "data_entrada": "2026-01-10T00:00:00",
            "situacao": "Em acompanhamento",
            "acompanhantes": [
                {
                    "id_pessoa": acompanhante.id,
                    "data_entrada": "2026-01-10T00:00:00",
                    "grau_parentesco": "Filho",
                }
            ],
        },
        headers=headers,
    )
    assert resposta.status_code == 201
    estadia_id = resposta.json()["id"]

    resposta = client.get(f"/api/estadias/{estadia_id}/acompanhantes", headers=headers)
    assert resposta.status_code == 200
    acompanhantes = resposta.json()
    assert len(acompanhantes) == 1
    assert acompanhantes[0]["id_pessoa"] == acompanhante.id
    assert acompanhantes[0]["grau_parentesco"] == "Filho"


def test_listar_filtrado_por_pessoa_acompanhante(client, db_session):
    # Busca global: achar a estadia onde a pessoa aparece como
    # `EstadiaAcompanhante`, não como titular do leito (`Estadia.id_pessoa`).
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante = Pessoa(
        nome="José da Silva", data_nascimento=date(1988, 5, 20), data_cadastro=date.today()
    )
    db_session.add(acompanhante)
    db_session.commit()
    db_session.refresh(acompanhante)

    resposta = client.post(
        "/api/estadias",
        json={
            "id_pessoa": deps["pessoa"].id,
            "id_quarto": deps["quarto"].id,
            "id_usuario": deps["usuario"].id,
            "data_entrada": "2026-01-10T00:00:00",
            "situacao": "Em acompanhamento",
            "acompanhantes": [
                {
                    "id_pessoa": acompanhante.id,
                    "data_entrada": "2026-01-10T00:00:00",
                    "grau_parentesco": "Filho",
                }
            ],
        },
        headers=headers,
    )
    estadia_id = resposta.json()["id"]

    resposta = client.get(
        "/api/estadias", params={"id_pessoa_acompanhante": acompanhante.id}, headers=headers
    )
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["items"][0]["id"] == estadia_id

    # A própria pessoa titular não deve aparecer pra esse filtro.
    resposta = client.get(
        "/api/estadias", params={"id_pessoa_acompanhante": deps["pessoa"].id}, headers=headers
    )
    assert resposta.json()["total"] == 0


def test_listar_filtrado_por_busca_nome_pessoa(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    outra_pessoa = Pessoa(nome="João Pereira", data_nascimento=date(1985, 3, 3), data_cadastro=date.today())
    db_session.add(outra_pessoa)
    db_session.commit()
    db_session.refresh(outra_pessoa)

    db_session.add_all(
        [
            Estadia(
                id_pessoa=deps["pessoa"].id,
                id_quarto=deps["quarto"].id,
                id_usuario=deps["usuario"].id,
                data_entrada=datetime(2026, 1, 1),
                situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
            ),
            Estadia(
                id_pessoa=outra_pessoa.id,
                id_quarto=deps["quarto"].id,
                id_usuario=deps["usuario"].id,
                data_entrada=datetime(2026, 1, 1),
                situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
            ),
        ]
    )
    db_session.commit()

    resposta = client.get("/api/estadias", params={"busca": "maria"}, headers=headers)

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["items"][0]["id_pessoa"] == deps["pessoa"].id


def test_listar_filtrado_por_situacao(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    db_session.add_all(
        [
            Estadia(
                id_pessoa=deps["pessoa"].id,
                id_quarto=deps["quarto"].id,
                id_usuario=deps["usuario"].id,
                data_entrada=datetime(2026, 1, 1),
                situacao=SituacaoEstadia.FINALIZADA,
            ),
            Estadia(
                id_pessoa=deps["pessoa"].id,
                id_quarto=deps["quarto"].id,
                id_usuario=deps["usuario"].id,
                data_entrada=datetime(2026, 2, 1),
                situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
            ),
        ]
    )
    db_session.commit()

    resposta = client.get("/api/estadias", params={"situacao": "Finalizada"}, headers=headers)

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["items"][0]["situacao"] == "Finalizada"


def test_encerrar_estadia(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.post(f"/api/estadias/{estadia.id}/encerrar", headers=headers)

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["situacao"] == "Finalizada"
    assert corpo["ativo"] is False


def test_encerrar_estadia_com_tempo_calculado(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.post(
        f"/api/estadias/{estadia.id}/encerrar",
        json={
            "data_saida": "2026-01-04T00:00:00",
            "tempo_estadia_valor": 3,
            "tempo_estadia_unidade": "dias",
        },
        headers=headers,
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["tempo_estadia_valor"] == 3
    assert corpo["tempo_estadia_unidade"] == "dias"


def test_encerrar_estadia_encerra_acompanhantes_sem_saida(client, db_session):
    # Acompanhante ainda "presente" (data_saida nula) não faz sentido
    # continuar assim numa estadia já finalizada — recebe a mesma
    # data_saida da estadia. Um acompanhante que já tinha saído antes não é
    # mexido (sua própria data_saida é preservada).
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante_presente = Pessoa(
        nome="João Souza", data_nascimento=date(1985, 5, 5), data_cadastro=date.today()
    )
    acompanhante_ja_saiu = Pessoa(
        nome="Ana Souza", data_nascimento=date(1986, 6, 6), data_cadastro=date.today()
    )
    db_session.add_all([acompanhante_presente, acompanhante_ja_saiu])
    db_session.commit()
    db_session.refresh(acompanhante_presente)
    db_session.refresh(acompanhante_ja_saiu)

    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    db_session.add_all(
        [
            EstadiaAcompanhante(
                id_estadia=estadia.id,
                id_pessoa=acompanhante_presente.id,
                data_entrada=datetime(2026, 1, 1),
                ocupa_leito=True,
            ),
            EstadiaAcompanhante(
                id_estadia=estadia.id,
                id_pessoa=acompanhante_ja_saiu.id,
                data_entrada=datetime(2026, 1, 1),
                data_saida=datetime(2026, 1, 2),
            ),
        ]
    )
    db_session.commit()

    resposta = client.post(
        f"/api/estadias/{estadia.id}/encerrar",
        json={"data_saida": "2026-01-04T00:00:00"},
        headers=headers,
    )
    assert resposta.status_code == 200

    resposta = client.get(f"/api/estadias/{estadia.id}/acompanhantes", headers=headers)
    acompanhantes = {a["id_pessoa"]: a for a in resposta.json()}
    assert acompanhantes[acompanhante_presente.id]["data_saida"] == "2026-01-04T00:00:00"
    assert acompanhantes[acompanhante_ja_saiu.id]["data_saida"] == "2026-01-02T00:00:00"


def test_adicionar_e_listar_acompanhante(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante = Pessoa(
        nome="João Souza", data_nascimento=date(1985, 5, 5), data_cadastro=date.today()
    )
    db_session.add(acompanhante)
    db_session.commit()
    db_session.refresh(acompanhante)

    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.post(
        f"/api/estadias/{estadia.id}/acompanhantes",
        json={
            "id_pessoa": acompanhante.id,
            "data_entrada": "2026-01-01T00:00:00",
            "grau_parentesco": "irmã",
        },
        headers=headers,
    )
    assert resposta.status_code == 201

    resposta = client.get(f"/api/estadias/{estadia.id}/acompanhantes", headers=headers)
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert len(corpo) == 1
    assert corpo[0]["grau_parentesco"] == "irmã"


def test_adicionar_acompanhante_rejeita_estadia_tipo_acompanhante(client, db_session):
    # Regra do time (2026-09-25): só estadia de paciente pode ter
    # acompanhante — uma estadia que já é de um acompanhante (tem leito
    # próprio) não tem sentido ter acompanhante dela mesma.
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante = Pessoa(
        nome="João Souza", data_nascimento=date(1985, 5, 5), data_cadastro=date.today()
    )
    db_session.add(acompanhante)
    db_session.commit()
    db_session.refresh(acompanhante)

    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
        tipo_pessoa=TipoPessoaEstadia.ACOMPANHANTE,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.post(
        f"/api/estadias/{estadia.id}/acompanhantes",
        json={
            "id_pessoa": acompanhante.id,
            "data_entrada": "2026-01-01T00:00:00",
            "grau_parentesco": "irmã",
        },
        headers=headers,
    )

    assert resposta.status_code == 400


def test_criar_estadia_tipo_acompanhante_rejeita_acompanhantes_aninhados(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante = Pessoa(
        nome="João Souza", data_nascimento=date(1985, 5, 5), data_cadastro=date.today()
    )
    db_session.add(acompanhante)
    db_session.commit()
    db_session.refresh(acompanhante)

    resposta = client.post(
        "/api/estadias",
        json={
            "id_pessoa": deps["pessoa"].id,
            "id_quarto": deps["quarto"].id,
            "id_usuario": deps["usuario"].id,
            "data_entrada": "2026-01-10T00:00:00",
            "situacao": "Em acompanhamento",
            "tipo_pessoa": "Acompanhante",
            "acompanhantes": [
                {
                    "id_pessoa": acompanhante.id,
                    "data_entrada": "2026-01-10T00:00:00",
                    "grau_parentesco": "Filho",
                }
            ],
        },
        headers=headers,
    )

    assert resposta.status_code == 400


def test_atualizar_rejeita_mudar_tipo_pessoa_com_acompanhantes(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante = Pessoa(
        nome="João Souza", data_nascimento=date(1985, 5, 5), data_cadastro=date.today()
    )
    db_session.add(acompanhante)
    db_session.commit()
    db_session.refresh(acompanhante)

    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    client.post(
        f"/api/estadias/{estadia.id}/acompanhantes",
        json={
            "id_pessoa": acompanhante.id,
            "data_entrada": "2026-01-01T00:00:00",
            "grau_parentesco": "irmã",
        },
        headers=headers,
    )

    resposta = client.put(
        f"/api/estadias/{estadia.id}",
        json={
            "id_pessoa": deps["pessoa"].id,
            "id_quarto": deps["quarto"].id,
            "id_usuario": deps["usuario"].id,
            "data_entrada": "2026-01-01T00:00:00",
            "situacao": "Em acompanhamento",
            "tipo_pessoa": "Acompanhante",
        },
        headers=headers,
    )

    assert resposta.status_code == 400


def test_adicionar_acompanhante_com_ocupa_leito(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante = Pessoa(
        nome="João Souza", data_nascimento=date(1985, 5, 5), data_cadastro=date.today()
    )
    db_session.add(acompanhante)
    db_session.commit()
    db_session.refresh(acompanhante)

    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.post(
        f"/api/estadias/{estadia.id}/acompanhantes",
        json={
            "id_pessoa": acompanhante.id,
            "data_entrada": "2026-01-01T00:00:00",
            "grau_parentesco": "irmã",
            "ocupa_leito": True,
        },
        headers=headers,
    )

    assert resposta.status_code == 201
    assert resposta.json()["ocupa_leito"] is True


def test_buscar_estadia_inexistente(client, usuario_assistente):
    resposta = client.get("/api/estadias/999", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 404


def test_acompanhantes_de_estadia_inexistente(client, usuario_assistente):
    resposta = client.get("/api/estadias/999/acompanhantes", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 404


def test_criar_estadia_registra_historico_de_inclusao(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])

    resposta = client.post(
        "/api/estadias",
        json={
            "id_pessoa": deps["pessoa"].id,
            "id_quarto": deps["quarto"].id,
            "id_usuario": deps["usuario"].id,
            "data_entrada": "2026-01-10T00:00:00",
            "situacao": "Em acompanhamento",
        },
        headers=headers,
    )
    estadia_id = resposta.json()["id"]

    resposta = client.get(f"/api/estadias/{estadia_id}/historico", headers=headers)

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert len(corpo) == 1
    assert corpo[0]["tipo"] == "Inclusão"
    assert corpo[0]["id_usuario"] == deps["usuario"].id


def test_atualizar_estadia_registra_historico_de_alteracao(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.put(
        f"/api/estadias/{estadia.id}",
        json={
            "id_pessoa": deps["pessoa"].id,
            "id_quarto": deps["quarto"].id,
            "id_usuario": deps["usuario"].id,
            "data_entrada": "2026-01-01T00:00:00",
            "situacao": "Aguardando retorno",
        },
        headers=headers,
    )
    assert resposta.status_code == 200

    resposta = client.get(f"/api/estadias/{estadia.id}/historico", headers=headers)
    corpo = resposta.json()
    assert len(corpo) == 1
    assert corpo[0]["tipo"] == "Alteração"
    # Enum precisa aparecer pelo `.value` ("Aguardando retorno"), não pelo
    # nome da instância Python ("SituacaoEstadia.AGUARDANDO_RETORNO").
    assert "Situação: Em acompanhamento -> Aguardando retorno" in corpo[0]["observacao"]


def test_atualizar_estadia_sem_mudanca_nao_registra_historico(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.put(
        f"/api/estadias/{estadia.id}",
        json={
            "id_pessoa": deps["pessoa"].id,
            "id_quarto": deps["quarto"].id,
            "id_usuario": deps["usuario"].id,
            "data_entrada": "2026-01-01T00:00:00",
            "situacao": "Em acompanhamento",
        },
        headers=headers,
    )
    assert resposta.status_code == 200

    resposta = client.get(f"/api/estadias/{estadia.id}/historico", headers=headers)
    assert resposta.json() == []


def test_encerrar_estadia_com_id_usuario_registra_historico(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.post(
        f"/api/estadias/{estadia.id}/encerrar",
        json={"id_usuario": deps["usuario"].id},
        headers=headers,
    )
    assert resposta.status_code == 200

    resposta = client.get(f"/api/estadias/{estadia.id}/historico", headers=headers)
    corpo = resposta.json()
    assert len(corpo) == 1
    assert corpo[0]["tipo"] == "Encerramento"


def test_encerrar_estadia_sem_id_usuario_nao_registra_historico(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    resposta = client.post(f"/api/estadias/{estadia.id}/encerrar", headers=headers)
    assert resposta.status_code == 200

    resposta = client.get(f"/api/estadias/{estadia.id}/historico", headers=headers)
    assert resposta.json() == []


def test_historico_de_estadia_inexistente(client, usuario_assistente):
    resposta = client.get("/api/estadias/999/historico", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 404


def test_encerrar_acompanhante_nao_finaliza_estadia_do_paciente(client, db_session):
    deps = _criar_dependencias(db_session)
    headers = cabecalho(deps["usuario"])
    acompanhante_pessoa = Pessoa(nome="José", data_nascimento=date(1988, 5, 20), data_cadastro=date.today())
    db_session.add(acompanhante_pessoa)
    db_session.commit()
    estadia = Estadia(
        id_pessoa=deps["pessoa"].id,
        id_quarto=deps["quarto"].id,
        id_usuario=deps["usuario"].id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    vinculo = EstadiaAcompanhante(
        id_estadia=estadia.id, id_pessoa=acompanhante_pessoa.id, data_entrada=datetime(2026, 1, 1), ocupa_leito=True
    )
    db_session.add(vinculo)
    db_session.commit()

    resposta = client.post(
        f"/api/estadias/{estadia.id}/acompanhantes/{vinculo.id}/encerrar",
        json={"data_saida": "2026-01-05T10:00:00"},
        headers=headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["data_saida"] == "2026-01-05T10:00:00"
    db_session.expire_all()
    assert db_session.get(Estadia, estadia.id).situacao == SituacaoEstadia.EM_ACOMPANHAMENTO

    outra = client.post(f"/api/estadias/{estadia.id + 99}/acompanhantes/{vinculo.id}/encerrar", json={}, headers=headers)
    assert outra.status_code == 404


@pytest.fixture()
def buscar_por_periodo(client, db_session):
    """Estadias nos limites de dezembro; devolve os dias de entrada achados."""
    deps = _criar_dependencias(db_session)
    for entrada, saida in [
        (datetime(2026, 11, 30, 23, 59, 59), datetime(2026, 12, 1)),
        (datetime(2026, 12, 1), datetime(2026, 12, 31, 23, 59, 59)),
        (datetime(2026, 12, 31, 23, 59, 59), None),
        (datetime(2027, 1, 1), datetime(2027, 1, 1, 8)),
    ]:
        db_session.add(
            Estadia(
                id_pessoa=deps["pessoa"].id,
                id_quarto=deps["quarto"].id,
                id_usuario=deps["usuario"].id,
                data_entrada=entrada,
                data_saida=saida,
                situacao=SituacaoEstadia.FINALIZADA
                if saida
                else SituacaoEstadia.EM_ACOMPANHAMENTO,
            )
        )
    db_session.commit()

    def buscar(**filtros) -> list[str]:
        corpo = client.get(
            "/api/estadias", params=filtros, headers=cabecalho(deps["usuario"])
        ).json()
        assert corpo["total"] == len(corpo["items"])
        return [e["data_entrada"][:10] for e in corpo["items"]]

    return buscar


def test_listar_por_periodo_de_entrada_inclui_os_dois_limites(buscar_por_periodo):
    mes = {"data_entrada_inicio": "2026-12-01", "data_entrada_fim": "2026-12-31"}

    assert buscar_por_periodo(**mes) == ["2026-12-31", "2026-12-01"]
    assert buscar_por_periodo(**mes, situacao="Finalizada") == ["2026-12-01"]
    assert buscar_por_periodo(data_entrada_inicio="2026-12-31") == ["2027-01-01", "2026-12-31"]
    assert buscar_por_periodo(data_entrada_fim="2026-11-30") == ["2026-11-30"]


def test_listar_por_periodo_de_saida_ignora_quem_nao_saiu(buscar_por_periodo):
    mes = {"data_saida_inicio": "2026-12-01", "data_saida_fim": "2026-12-31"}

    assert buscar_por_periodo(**mes) == ["2026-12-01", "2026-11-30"]
    assert buscar_por_periodo(**mes, data_entrada_inicio="2026-12-01") == ["2026-12-01"]


def test_listar_com_data_invalida(client, usuario_assistente):
    resposta = client.get(
        "/api/estadias",
        params={"data_entrada_inicio": "ontem"},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 422
