from datetime import date, datetime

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


def test_listar_exige_login(client):
    resposta = client.get("/api/quartos")

    assert resposta.status_code == 401


def test_listar_vazio(client, usuario_assistente):
    resposta = client.get("/api/quartos", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 200
    assert resposta.json() == []


def test_listar_nao_traz_inativo_por_padrao(client, db_session, usuario_assistente):
    db_session.add_all(
        [
            Quarto(numero="11", leito=4, ativo=True),
            Quarto(numero="99", leito=0, ativo=False),
        ]
    )
    db_session.commit()

    resposta = client.get("/api/quartos", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert len(corpo) == 1
    assert corpo[0]["numero"] == "11"


def test_listar_todos_com_apenas_ativos_false(client, db_session, usuario_assistente):
    db_session.add_all(
        [
            Quarto(numero="11", leito=4, ativo=True),
            Quarto(numero="99", leito=0, ativo=False),
        ]
    )
    db_session.commit()

    resposta = client.get(
        "/api/quartos", params={"apenas_ativos": False}, headers=cabecalho(usuario_assistente)
    )

    assert resposta.status_code == 200
    assert len(resposta.json()) == 2


def test_criar_e_buscar_quarto(client, usuario_assistente):
    headers = cabecalho(usuario_assistente)
    resposta = client.post(
        "/api/quartos",
        json={"descricao": "Cadeirante", "numero": "16", "leito": 2},
        headers=headers,
    )
    assert resposta.status_code == 201
    quarto_id = resposta.json()["id"]

    resposta = client.get(f"/api/quartos/{quarto_id}", headers=headers)
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["numero"] == "16"
    assert corpo["leito"] == 2
    assert corpo["ativo"] is True


def test_atualizar_quarto(client, usuario_assistente):
    headers = cabecalho(usuario_assistente)
    resposta = client.post("/api/quartos", json={"numero": "20", "leito": 2}, headers=headers)
    quarto_id = resposta.json()["id"]

    resposta = client.put(
        f"/api/quartos/{quarto_id}",
        json={"descricao": "Reformado", "numero": "20", "leito": 3},
        headers=headers,
    )

    assert resposta.status_code == 200
    assert resposta.json()["leito"] == 3
    assert resposta.json()["descricao"] == "Reformado"


def test_inativar_quarto(client, usuario_assistente):
    headers = cabecalho(usuario_assistente)
    resposta = client.post("/api/quartos", json={"numero": "21", "leito": 2}, headers=headers)
    quarto_id = resposta.json()["id"]

    resposta = client.delete(f"/api/quartos/{quarto_id}", headers=headers)
    assert resposta.status_code == 204

    resposta = client.get("/api/quartos", headers=headers)
    assert resposta.json() == []


def test_buscar_quarto_inexistente(client, usuario_assistente):
    resposta = client.get("/api/quartos/999", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 404


def test_atualizar_quarto_inexistente(client, usuario_assistente):
    resposta = client.put(
        "/api/quartos/999", json={"numero": "1", "leito": 1}, headers=cabecalho(usuario_assistente)
    )

    assert resposta.status_code == 404


def test_criar_quarto_rejeita_leito_nao_numerico(client, usuario_assistente):
    resposta = client.post(
        "/api/quartos",
        json={"numero": "22", "leito": "2 leitos"},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 422


def test_listar_ocupacao(client, db_session):
    # Quarto de 1 leito com 3 estadias "Em acompanhamento" — cenário real
    # (achado 2026-09-12): só a mais recente conta como ocupante, as outras
    # duas (mais antigas, provavelmente esquecidas sem finalizar) viram
    # pendentes_revisao.
    pessoa = Pessoa(nome="Maria da Silva", data_nascimento=date(1990, 1, 1), data_cadastro=date.today())
    usuario = Usuario(caaf_id=101, nome="Joana", perfil="geral")
    quarto_com_excedente = Quarto(numero="11", leito=1, ativo=True)
    quarto_vazio = Quarto(numero="12", leito=3, ativo=True)
    quarto_inativo = Quarto(numero="99", leito=1, ativo=False)
    db_session.add_all([pessoa, usuario, quarto_com_excedente, quarto_vazio, quarto_inativo])
    db_session.commit()
    db_session.refresh(pessoa)
    db_session.refresh(usuario)
    db_session.refresh(quarto_com_excedente)

    db_session.add_all(
        [
            Estadia(
                id_pessoa=pessoa.id,
                id_quarto=quarto_com_excedente.id,
                id_usuario=usuario.id,
                data_entrada=datetime(2018, 11, 17),
                situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
            ),
            Estadia(
                id_pessoa=pessoa.id,
                id_quarto=quarto_com_excedente.id,
                id_usuario=usuario.id,
                data_entrada=datetime(2020, 3, 1),
                situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
            ),
            Estadia(
                id_pessoa=pessoa.id,
                id_quarto=quarto_com_excedente.id,
                id_usuario=usuario.id,
                data_entrada=datetime(2026, 1, 3),
                situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
            ),
            # Finalizada não conta pra ocupação nem pra pendentes.
            Estadia(
                id_pessoa=pessoa.id,
                id_quarto=quarto_com_excedente.id,
                id_usuario=usuario.id,
                data_entrada=datetime(2026, 1, 4),
                situacao=SituacaoEstadia.FINALIZADA,
            ),
        ]
    )
    db_session.commit()

    resposta = client.get("/api/quartos/ocupacao", headers=cabecalho(usuario))

    assert resposta.status_code == 200
    corpo = {q["numero"]: q for q in resposta.json()}
    assert set(corpo.keys()) == {"11", "12"}  # quarto inativo não aparece

    quarto_11 = corpo["11"]
    assert quarto_11["leito"] == 1
    assert len(quarto_11["ocupantes"]) == 1
    assert quarto_11["ocupantes"][0]["data_entrada"] == "2026-01-03T00:00:00"
    assert len(quarto_11["pendentes_revisao"]) == 2

    quarto_12 = corpo["12"]
    assert quarto_12["leito"] == 3
    assert quarto_12["ocupantes"] == []
    assert quarto_12["pendentes_revisao"] == []


def test_listar_ocupacao_com_acompanhante_ocupando_leito(client, db_session):
    # Acompanhante com `ocupa_leito=True` disputa vaga no mesmo quarto do
    # paciente que acompanha, junto com o titular — e vem marcado
    # `acompanhante=True` pro front colorir diferente.
    paciente = Pessoa(nome="Maria da Silva", data_nascimento=date(1990, 1, 1), data_cadastro=date.today())
    acompanhante_pessoa = Pessoa(
        nome="José da Silva", data_nascimento=date(1988, 5, 20), data_cadastro=date.today()
    )
    usuario = Usuario(caaf_id=102, nome="Joana", perfil="geral")
    quarto = Quarto(numero="30", leito=2, ativo=True)
    db_session.add_all([paciente, acompanhante_pessoa, usuario, quarto])
    db_session.commit()
    db_session.refresh(paciente)
    db_session.refresh(acompanhante_pessoa)
    db_session.refresh(usuario)
    db_session.refresh(quarto)

    estadia = Estadia(
        id_pessoa=paciente.id,
        id_quarto=quarto.id,
        id_usuario=usuario.id,
        data_entrada=datetime(2026, 1, 1),
        situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
    )
    db_session.add(estadia)
    db_session.commit()
    db_session.refresh(estadia)

    vinculo = EstadiaAcompanhante(
        id_estadia=estadia.id,
        id_pessoa=acompanhante_pessoa.id,
        data_entrada=datetime(2026, 1, 1),
        grau_parentesco="Filho",
        ocupa_leito=True,
    )
    db_session.add(vinculo)
    db_session.commit()

    resposta = client.get("/api/quartos/ocupacao", headers=cabecalho(usuario))

    assert resposta.status_code == 200
    quarto_30 = next(q for q in resposta.json() if q["numero"] == "30")
    assert len(quarto_30["ocupantes"]) == 2
    ocupantes_por_pessoa = {o["id_pessoa"]: o for o in quarto_30["ocupantes"]}
    assert ocupantes_por_pessoa[paciente.id]["acompanhante"] is False
    assert ocupantes_por_pessoa[acompanhante_pessoa.id]["acompanhante"] is True
    assert ocupantes_por_pessoa[acompanhante_pessoa.id]["id_estadia"] == estadia.id
    assert ocupantes_por_pessoa[acompanhante_pessoa.id]["id_estadia_acompanhante"] == vinculo.id
    assert ocupantes_por_pessoa[paciente.id]["id_estadia_acompanhante"] is None


def test_listar_ocupacao_com_titular_tipo_acompanhante(client, db_session):
    # Estadia com leito próprio cujo tipo_pessoa é Acompanhante (não um
    # EstadiaAcompanhante.ocupa_leito) também deve vir marcada
    # `acompanhante=True`, pro front colorir o leito igual.
    pessoa = Pessoa(nome="Ana Souza", data_nascimento=date(1985, 4, 10), data_cadastro=date.today())
    usuario = Usuario(caaf_id=103, nome="Joana", perfil="geral")
    quarto = Quarto(numero="40", leito=2, ativo=True)
    db_session.add_all([pessoa, usuario, quarto])
    db_session.commit()
    db_session.refresh(pessoa)
    db_session.refresh(usuario)
    db_session.refresh(quarto)

    db_session.add(
        Estadia(
            id_pessoa=pessoa.id,
            id_quarto=quarto.id,
            id_usuario=usuario.id,
            data_entrada=datetime(2026, 1, 1),
            situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
            tipo_pessoa=TipoPessoaEstadia.ACOMPANHANTE,
        )
    )
    db_session.commit()

    resposta = client.get("/api/quartos/ocupacao", headers=cabecalho(usuario))

    assert resposta.status_code == 200
    quarto_40 = next(q for q in resposta.json() if q["numero"] == "40")
    assert len(quarto_40["ocupantes"]) == 1
    assert quarto_40["ocupantes"][0]["acompanhante"] is True


def test_listar_por_situacao_e_busca(client, db_session, usuario_geral):
    pessoa = Pessoa(nome="Ana Souza", data_nascimento=date(1985, 4, 10))
    lotado = Quarto(numero="11", leito=1)
    com_vaga = Quarto(numero="12", leito=2, descricao="Cadeirante")
    vazio = Quarto(numero="13", leito=1)
    sala = Quarto(numero="Sala de Convivência", leito=0)
    inativo = Quarto(numero="99", leito=3, ativo=False)
    db_session.add_all([pessoa, lotado, com_vaga, vazio, sala, inativo])
    db_session.commit()
    for quarto, situacao in [
        (lotado, SituacaoEstadia.EM_ACOMPANHAMENTO),
        (com_vaga, SituacaoEstadia.EM_ACOMPANHAMENTO),
        (vazio, SituacaoEstadia.FINALIZADA),
    ]:
        db_session.add(
            Estadia(
                id_pessoa=pessoa.id,
                id_quarto=quarto.id,
                id_usuario=usuario_geral.id,
                data_entrada=datetime(2026, 1, 1),
                situacao=situacao,
            )
        )
    db_session.commit()

    def numeros(**filtros):
        resposta = client.get("/api/quartos", params=filtros, headers=cabecalho(usuario_geral))
        return [q["numero"] for q in resposta.json()]

    assert numeros(situacao="ativos") == ["11", "12", "13", "Sala de Convivência"]
    assert numeros(situacao="com_vaga") == ["12", "13"]
    assert numeros(situacao="lotados") == ["11"]
    assert numeros(situacao="inativos") == ["99"]
    assert len(numeros(situacao="todos")) == 5
    assert numeros(situacao="com_vaga", busca="cadeir") == ["12"]
    assert numeros(situacao="todos", busca="3") == ["13", "99"]
