from datetime import date, datetime, timedelta

import pytest

from app.features.emprestimos.models import Emprestimo, EmprestimoHistorico
from app.features.estadias.models import EstadiaHistorico
from app.features.materiais.models import Material
from app.features.materiais_locais.models import MaterialLocal
from app.features.pessoas.models import Pessoa
from app.features.quartos.models import Quarto
from app.features.usuarios.models import Usuario
from tests.caaf import cabecalho, cabecalho_token


@pytest.fixture()
def bia(db_session) -> Usuario:
    usuario = Usuario(caaf_id=101, nome="Bia", perfil="geral")
    db_session.add(usuario)
    db_session.commit()
    return usuario


def _administrador(usuario) -> dict[str, str]:
    setores = {"abrigo": "geral", "caaf": "administrador"}
    return cabecalho_token(sub=str(usuario.caaf_id), nome=usuario.nome, setores=setores)


def _acoes(client, usuario, headers=None, **params) -> list[str]:
    r = client.get("/api/atividades", params=params, headers=headers or cabecalho(usuario))
    assert r.status_code == 200, r.text
    return [a["acao"] for a in r.json()]


def test_exige_acesso_ao_abrigo(client):
    assert client.get("/api/atividades").status_code == 401
    sem_acesso = cabecalho_token(setores={"central": "gerente"})
    assert client.get("/api/atividades", headers=sem_acesso).status_code == 403


@pytest.mark.usefixtures("hoje_fixo")
def test_estadia_sem_nome_de_atendido(client, db_session, bia):
    pessoa = Pessoa(nome="Maria da Silva", data_nascimento=date(1990, 1, 1))
    quarto = Quarto(numero="11", leito=4)
    db_session.add_all([pessoa, quarto])
    db_session.commit()
    dados = {
        "id_pessoa": pessoa.id,
        "id_quarto": quarto.id,
        "id_usuario": bia.id,
        "data_entrada": "2026-01-10T00:00:00",
        "situacao": "Em acompanhamento",
    }
    h = cabecalho(bia)
    estadia = client.post("/api/estadias", json=dados, headers=h).json()["id"]
    url = f"/api/estadias/{estadia}/encerrar"
    assert client.post(url, json={"id_usuario": bia.id}, headers=h).status_code == 200

    r = client.get("/api/atividades", headers=h)
    assert [a["acao"] for a in r.json()] == ["Estadia encerrada", "Estadia cadastrada"]
    assert set(r.json()[0]) == {"quando", "acao", "autor", "tipo", "caminho"}
    assert r.json()[0]["tipo"] == "estadia"
    assert r.json()[0]["autor"] == "Bia"
    assert r.json()[0]["caminho"] == f"/estadias/{estadia}/editar"
    assert r.json()[0]["quando"].endswith("Z")
    assert "Maria" not in r.text


def test_emprestimo_com_varios_materiais_vira_uma_linha(client, db_session, bia):
    emprestimo = Emprestimo(id_pessoa=1, id_usuario=bia.id, situacao="Pendente")
    db_session.add(emprestimo)
    db_session.commit()
    inicio = datetime(2026, 12, 1, 12)

    def gravar(tipo, minutos, observacao="Muleta (situação: Pendente)"):
        db_session.add(
            EmprestimoHistorico(
                id_emprestimo=emprestimo.id,
                id_usuario=bia.id,
                tipo=tipo,
                observacao=observacao,
                data_cadastro=inicio + timedelta(minutes=minutos),
            )
        )
        db_session.commit()

    gravar("Inclusão", 0)
    gravar("Item incluído", 0)
    gravar("Item incluído", 0)
    gravar("Item incluído", 30)
    gravar("Item alterado", 60, "Item alterado: Muleta (situação: Devolvido)")
    gravar("Item alterado", 60, "Item alterado: Bengala (situação: Devolvido)")
    assert _acoes(client, bia) == [
        "Material de empréstimo devolvido",
        "Material incluído em empréstimo",
        "Empréstimo solidário cadastrado",
    ]
    assert len(_acoes(client, bia, tipo="emprestimo")) == 3
    assert _acoes(client, bia, tipo="estadia") == []


def test_cadastro_real_de_emprestimo(client, db_session, bia):
    pessoa = Pessoa(nome="Maria da Silva", data_nascimento=date(1990, 1, 1))
    local = MaterialLocal(nome="Casa")
    db_session.add_all([pessoa, local])
    db_session.commit()
    material = Material(
        descricao="Muleta", situacao="Disponível", id_local=local.id, disponivel_emprestimo=True
    )
    db_session.add(material)
    db_session.commit()
    r = client.post(
        "/api/emprestimos",
        json={
            "id_pessoa": pessoa.id,
            "id_usuario": bia.id,
            "itens": [{"id_material": material.id, "id_usuario": bia.id}],
        },
        headers=cabecalho(bia),
    )
    assert r.status_code == 201, r.text
    assert _acoes(client, bia) == ["Empréstimo solidário cadastrado"]


def test_autor_antigo_tipo_desconhecido_e_limite(client, db_session, bia, usuario_legado):
    for minuto, tipo in enumerate(["Inclusão", "Alteração", "Encerramento", "Outro"]):
        db_session.add(
            EstadiaHistorico(
                id_estadia=1,
                id_usuario=usuario_legado.id,
                tipo=tipo,
                observacao="Texto livre",
                data_cadastro=datetime(2020, 1, 1, 8, minuto),
            )
        )
    db_session.commit()
    todas = _administrador(bia)
    r = client.get("/api/atividades", headers=todas)
    assert {a["autor"] for a in r.json()} == {"Usuário antigo"}
    assert "Texto livre" not in r.text
    # Quem não é administrador vê só o que fez.
    assert _acoes(client, bia) == []
    assert _acoes(client, bia, todas, limite=2) == ["Estadia encerrada", "Estadia alterada"]
    assert client.get("/api/atividades?limite=51", headers=cabecalho(bia)).status_code == 422
