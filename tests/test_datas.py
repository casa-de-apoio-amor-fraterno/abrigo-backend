from datetime import UTC, date, datetime

import pytest

from app.core import datas
from app.features.avaliacao_social.models import AvaliacaoSocial
from app.features.emprestimos.models import Emprestimo
from app.features.estadias.models import Estadia, EstadiaAcompanhante, SituacaoEstadia
from app.features.pessoas.models import Pessoa, PessoaContato
from app.features.quartos.models import Quarto
from app.features.voluntarios.models import Voluntario
from tests.caaf import cabecalho

# Hoje é 24/12/2026 em todos os testes.
pytestmark = pytest.mark.usefixtures("hoje_fixo")


@pytest.fixture()
def cab(usuario_assistente) -> dict:
    return cabecalho(usuario_assistente)


@pytest.fixture()
def pessoa(db_session) -> Pessoa:
    pessoa = Pessoa(
        nome="Pessoa Teste",
        data_nascimento=date(1990, 1, 1),
        data_cadastro=date(2026, 1, 1),
        contatos=[PessoaContato(numero="42999990000", principal=True)],
    )
    db_session.add(pessoa)
    db_session.commit()
    return pessoa


@pytest.fixture()
def emprestimo(db_session, pessoa, usuario_assistente):
    def criar(**campos) -> Emprestimo:
        novo = Emprestimo(
            id_pessoa=pessoa.id, id_usuario=usuario_assistente.id, situacao="Pendente", **campos
        )
        db_session.add(novo)
        db_session.commit()
        return novo

    return criar


@pytest.fixture()
def estadia(db_session, pessoa, usuario_assistente):
    def criar(entrada: datetime, saida: datetime | None = None) -> Estadia:
        quarto = Quarto(numero="11", leito=4)
        db_session.add(quarto)
        db_session.flush()
        nova = Estadia(
            id_pessoa=pessoa.id,
            id_quarto=quarto.id,
            id_usuario=usuario_assistente.id,
            data_entrada=entrada,
            data_saida=saida,
            situacao=SituacaoEstadia.EM_ACOMPANHAMENTO,
        )
        db_session.add(nova)
        db_session.commit()
        return nova

    return criar


def _corpo_emprestimo(pessoa, usuario, **datas_do_emprestimo) -> dict:
    return {"id_pessoa": pessoa.id, "id_usuario": usuario.id, **datas_do_emprestimo}


def _corpo_estadia(estadia: Estadia, **campos) -> dict:
    return {
        "id_pessoa": estadia.id_pessoa,
        "id_quarto": estadia.id_quarto,
        "id_usuario": estadia.id_usuario,
        "situacao": "Em acompanhamento",
        "data_entrada": estadia.data_entrada.isoformat(),
        "data_saida": estadia.data_saida and estadia.data_saida.isoformat(),
        **campos,
    }


@pytest.mark.parametrize(
    ("data", "meses", "esperada"),
    [
        (date(2028, 2, 29), -12, date(2027, 2, 28)),
        (date(2026, 1, 31), 1, date(2026, 2, 28)),
        (date(2026, 12, 24), 12, date(2027, 12, 24)),
    ],
)
def test_somar_meses(data, meses, esperada):
    assert datas.somar_meses(data, meses) == esperada


def test_ano_sem_sentido_nao_quebra_o_calculo():
    assert datas.um_ano_antes(date(2, 1, 1)) == date(1899, 1, 1)


@pytest.mark.parametrize(
    ("campos", "status"),
    [
        ({"data_emprestimo": "2025-12-24"}, 201),
        ({"data_emprestimo": "2025-12-23"}, 422),
        ({"data_emprestimo": "2026-12-24"}, 201),
        ({"data_emprestimo": "2026-12-25"}, 422),
        ({"data_devolucao": "2027-12-24"}, 201),
        ({"data_devolucao": "2027-12-25"}, 422),
        ({"data_devolucao": "2025-12-24"}, 201),
        ({"data_devolucao": "2025-12-23"}, 422),
        ({"data_emprestimo": "2026-12-20", "data_devolucao": "2026-12-20"}, 201),
        ({"data_emprestimo": "2026-12-20", "data_devolucao": "2026-12-19"}, 422),
        ({}, 201),
    ],
)
def test_criar_emprestimo(client, cab, pessoa, usuario_assistente, campos, status):
    corpo = _corpo_emprestimo(pessoa, usuario_assistente, **campos)

    resposta = client.post("/api/emprestimos", json=corpo, headers=cab)

    assert resposta.status_code == status


def test_mensagem_diz_o_campo_e_o_intervalo(client, cab, pessoa, usuario_assistente):
    corpo = _corpo_emprestimo(pessoa, usuario_assistente, data_emprestimo="2029-12-20")

    resposta = client.post("/api/emprestimos", json=corpo, headers=cab)

    assert resposta.json()["detail"] == (
        "Confira a data de empréstimo: use de 24/12/2025 a 24/12/2026"
    )
    assert client.get("/api/emprestimos", headers=cab).json()["total"] == 0


@pytest.mark.parametrize(
    ("campos", "status"),
    [
        # Nada mudou, embora a devolução esteja antes do empréstimo.
        ({}, 200),
        # O ano conta a partir da data que o registro já tinha.
        ({"data_emprestimo": "2019-03-01"}, 200),
        ({"data_emprestimo": "2018-02-09"}, 422),
        ({"data_emprestimo": "2019-03-02"}, 422),
        ({"data_devolucao": "2020-06-01"}, 200),
        ({"data_devolucao": "2027-12-25"}, 422),
        ({"data_emprestimo": None, "data_devolucao": None}, 200),
    ],
)
def test_corrigir_emprestimo_antigo(
    client, cab, pessoa, usuario_assistente, emprestimo, campos, status
):
    antigo = emprestimo(data_emprestimo=date(2020, 5, 10), data_devolucao=date(2019, 3, 1))
    corpo = _corpo_emprestimo(
        pessoa,
        usuario_assistente,
        **{"data_emprestimo": "2020-05-10", "data_devolucao": "2019-03-01", **campos},
    )

    resposta = client.put(f"/api/emprestimos/{antigo.id}", json=corpo, headers=cab)

    assert resposta.status_code == status


@pytest.mark.parametrize(
    ("data", "status"),
    [
        ("2024-02-01", 200),
        ("2024-01-31", 422),
        ("2026-12-24", 200),
        ("2026-12-25", 422),
        (None, 200),
    ],
)
def test_devolver_vai_do_emprestimo_ate_hoje(client, cab, emprestimo, data, status):
    antigo = emprestimo(data_emprestimo=date(2024, 2, 1))

    resposta = client.post(
        f"/api/emprestimos/{antigo.id}/devolver",
        json={"id_usuario": 1, "data_devolucao": data},
        headers=cab,
    )

    assert resposta.status_code == status


@pytest.mark.parametrize(("dias", "status"), [(365, 200), (366, 422), (10**12, 422)])
def test_renovar_ate_um_ano(client, cab, db_session, emprestimo, dias, status):
    atual = emprestimo(data_devolucao=date(2026, 12, 24))

    resposta = client.post(
        f"/api/emprestimos/{atual.id}/renovar", json={"id_usuario": 1, "dias": dias}, headers=cab
    )

    assert resposta.status_code == status
    db_session.refresh(atual)
    assert atual.data_devolucao == (date(2027, 12, 24) if status == 200 else date(2026, 12, 24))


@pytest.mark.parametrize(
    ("entrada", "saida", "status"),
    [
        ("2025-12-24T00:00", None, 201),
        ("2025-12-23T23:59", None, 422),
        ("2026-12-24T23:59", None, 201),
        ("2026-12-25T00:00", None, 422),
        ("2026-12-20T10:00", "2026-12-20T10:00", 201),
        ("2026-12-20T10:00", "2026-12-20T09:59", 422),
        ("2026-12-20T10:00", "2026-12-25T00:00", 422),
        # Com fuso: já é dia 25 em UTC, mas ainda 24 no Brasil.
        ("2026-12-25T02:00:00Z", None, 201),
    ],
)
def test_criar_estadia(client, cab, db_session, estadia, entrada, saida, status):
    modelo = estadia(datetime(2026, 1, 1))
    corpo = _corpo_estadia(modelo, data_entrada=entrada, data_saida=saida)

    assert client.post("/api/estadias", json=corpo, headers=cab).status_code == status


@pytest.mark.parametrize(
    ("campos", "status"),
    [
        ({}, 200),
        # A tela devolve a hora sem os segundos.
        ({"data_entrada": "2020-05-10T08:30", "data_saida": "2019-03-01T09:00"}, 200),
        ({"data_entrada": "2019-02-20T08:30"}, 200),
        ({"data_entrada": "2019-03-01T09:01"}, 422),
        ({"data_entrada": "2018-02-28T08:30"}, 422),
        ({"data_saida": "2020-05-12T08:30"}, 200),
        ({"data_saida": "2020-05-09T08:30"}, 422),
    ],
)
def test_corrigir_estadia_antiga(client, cab, estadia, campos, status):
    antiga = estadia(datetime(2020, 5, 10, 8, 30, 45), datetime(2019, 3, 1, 9, 0, 10))

    resposta = client.put(
        f"/api/estadias/{antiga.id}", json=_corpo_estadia(antiga, **campos), headers=cab
    )

    assert resposta.status_code == status


@pytest.mark.parametrize(
    ("saida", "status"),
    [
        ("2020-05-10T08:30", 200),
        ("2020-05-10T08:29", 422),
        ("2026-12-24T23:59", 200),
        ("2026-12-25T00:00", 422),
        (None, 200),
    ],
)
def test_encerrar_estadia_antiga_ainda_aberta(client, cab, db_session, estadia, saida, status):
    antiga = estadia(datetime(2020, 5, 10, 8, 30, 45))

    resposta = client.post(
        f"/api/estadias/{antiga.id}/encerrar", json={"data_saida": saida}, headers=cab
    )

    assert resposta.status_code == status
    db_session.refresh(antiga)
    assert (antiga.data_saida is not None) == (status == 200)


def test_encerrar_antes_da_entrada_do_acompanhante(client, cab, db_session, estadia, pessoa):
    aberta = estadia(datetime(2026, 12, 1))
    db_session.add(
        EstadiaAcompanhante(
            id_estadia=aberta.id, id_pessoa=pessoa.id, data_entrada=datetime(2026, 12, 10)
        )
    )
    db_session.commit()

    def encerrar(saida: str) -> int:
        return client.post(
            f"/api/estadias/{aberta.id}/encerrar", json={"data_saida": saida}, headers=cab
        ).status_code

    assert encerrar("2026-12-09T23:59") == 422
    assert encerrar("2026-12-10T00:00") == 200


@pytest.mark.parametrize(
    ("entrada", "saida", "status"),
    [
        # O paciente entrou em 10/05/2020: o acompanhante pode ter vindo desde então.
        ("2020-05-10T00:00", None, 201),
        ("2020-05-09T00:00", None, 422),
        ("2026-12-25T00:00", None, 422),
        ("2026-12-20T00:00", "2026-12-20T00:00", 201),
        ("2026-12-20T00:00", "2026-12-19T00:00", 422),
        ("2026-12-20T00:00", "2026-12-25T00:00", 422),
    ],
)
def test_acompanhante(client, cab, estadia, pessoa, entrada, saida, status):
    antiga = estadia(datetime(2020, 5, 10, 8, 30))
    corpo = {"id_pessoa": pessoa.id, "data_entrada": entrada, "data_saida": saida}

    resposta = client.post(f"/api/estadias/{antiga.id}/acompanhantes", json=corpo, headers=cab)

    assert resposta.status_code == status


def test_acompanhante_errado_nao_grava_a_estadia(client, cab, estadia, pessoa):
    modelo = estadia(datetime(2026, 1, 1))
    corpo = _corpo_estadia(
        modelo, acompanhantes=[{"id_pessoa": pessoa.id, "data_entrada": "2029-01-01T00:00"}]
    )

    assert client.post("/api/estadias", json=corpo, headers=cab).status_code == 422
    assert client.get("/api/estadias", headers=cab).json()["total"] == 1


def test_saida_do_acompanhante_nao_vem_antes_da_entrada(client, cab, estadia, pessoa):
    aberta = estadia(datetime(2026, 12, 1))
    url = f"/api/estadias/{aberta.id}/acompanhantes"
    corpo = {"id_pessoa": pessoa.id, "data_entrada": "2026-12-10T00:00"}
    url += f"/{client.post(url, json=corpo, headers=cab).json()['id']}/encerrar"

    def encerrar(saida: str) -> int:
        return client.post(url, json={"data_saida": saida}, headers=cab).status_code

    assert encerrar("2026-12-09T00:00") == 422
    assert encerrar("2026-12-10T00:00") == 200


NASCIMENTOS = [
    ("1906-12-24", True),
    ("1906-12-23", False),
    ("2026-12-24", True),
    ("2026-12-25", False),
]


@pytest.mark.parametrize(("data", "aceita"), NASCIMENTOS)
def test_nascimento_em_cadastro_novo(client, cab, data, aceita):
    dados = {"nome": "Pessoa Nova", "data_nascimento": data}
    esperado = 201 if aceita else 422

    pessoa = client.post(
        "/api/pessoas", json={**dados, "contatos": [{"numero": "42999990000"}]}, headers=cab
    )
    voluntario = client.post("/api/voluntarios", json=dados, headers=cab)
    solicitacao = client.post(
        "/api/solicitacoes-cadastro", data={**dados, "telefone": "42999990000"}
    )

    assert pessoa.status_code == esperado
    assert voluntario.status_code == esperado
    assert solicitacao.status_code == esperado


@pytest.mark.parametrize("modulo", ["pessoas", "voluntarios"])
def test_nascimento_antigo_fora_do_limite_continua_editavel(
    client, cab, db_session, pessoa, modulo
):
    registro = pessoa
    if modulo == "voluntarios":
        registro = Voluntario(nome="Voluntário Teste")
        db_session.add(registro)
    registro.data_nascimento = date(2072, 3, 4)
    db_session.commit()

    def salvar(data: str) -> int:
        corpo = {"nome": "Nome Corrigido", "data_nascimento": data}
        return client.put(f"/api/{modulo}/{registro.id}", json=corpo, headers=cab).status_code

    assert salvar("2072-03-04") == 200
    assert salvar("2072-03-05") == 422
    assert salvar("1972-03-04") == 200


@pytest.mark.parametrize(
    ("data", "status"),
    [("2025-12-24", 201), ("2025-12-23", 422), ("2026-12-24", 201), ("2026-12-25", 422)],
)
def test_avaliacao_social(client, cab, pessoa, data, status):
    resposta = client.post(
        f"/api/pessoas/{pessoa.id}/avaliacoes-sociais", json={"data_movimento": data}, headers=cab
    )

    assert resposta.status_code == status


def test_avaliacao_social_antiga_continua_editavel(client, cab, db_session, pessoa):
    avaliacao = AvaliacaoSocial(id_pessoa=pessoa.id, data_movimento=datetime(2015, 4, 2, 14, 20))
    db_session.add(avaliacao)
    db_session.commit()

    def salvar(data: str) -> int:
        url = f"/api/pessoas/{pessoa.id}/avaliacoes-sociais/{avaliacao.id}"
        return client.put(url, json={"data_movimento": data}, headers=cab).status_code

    assert salvar("2015-04-02") == 200
    assert salvar("2029-04-02") == 422
    assert salvar("2014-04-01") == 422


def test_horario_com_fuso_vira_hora_do_brasil():
    assert datas.minuto(datetime(2026, 12, 25, 2, 0, 30, tzinfo=UTC)) == datetime(
        2026, 12, 24, 23, 0
    )
