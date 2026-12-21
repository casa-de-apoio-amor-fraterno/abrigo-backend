from datetime import date

from sqlalchemy import event

from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.materiais.models import Material
from app.features.materiais_locais.models import MaterialLocal
from app.features.pessoas.models import Pessoa
from tests.caaf import cabecalho


def test_listar_exige_login(client):
    resposta = client.get("/api/materiais")

    assert resposta.status_code == 401


def test_listar_vazio(client, usuario_assistente):
    resposta = client.get("/api/materiais", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 200
    assert resposta.json() == {"items": [], "total": 0}


def test_listar_com_busca_por_descricao(client, db_session, usuario_assistente, local_casa):
    db_session.add_all(
        [
            Material(descricao="Cadeira de rodas", situacao="Disponível", id_local=local_casa.id),
            Material(descricao="Muletas", situacao="Disponível", id_local=local_casa.id),
        ]
    )
    db_session.commit()

    resposta = client.get(
        "/api/materiais", params={"busca": "cadeira"}, headers=cabecalho(usuario_assistente)
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["items"][0]["descricao"] == "Cadeira de rodas"


def test_listar_apenas_disponiveis_emprestimo(client, db_session, usuario_assistente, local_casa):
    db_session.add_all(
        [
            Material(
                descricao="Cadeira de rodas",
                situacao="Disponível",
                id_local=local_casa.id,
                disponivel_emprestimo=True,
            ),
            Material(
                descricao="Impressora", situacao="Disponível", id_local=local_casa.id, disponivel_emprestimo=False
            ),
        ]
    )
    db_session.commit()

    resposta = client.get(
        "/api/materiais",
        params={"apenas_disponiveis_emprestimo": True},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["items"][0]["descricao"] == "Cadeira de rodas"


def test_listar_nao_traz_inativo(client, db_session, usuario_assistente, local_casa):
    db_session.add(Material(descricao="Inutilizado", situacao="Inutilizado", id_local=local_casa.id, ativo=False))
    db_session.commit()

    resposta = client.get("/api/materiais", headers=cabecalho(usuario_assistente))

    assert resposta.json()["total"] == 0


def test_listar_traz_ativo_nulo(client, db_session, usuario_assistente, local_casa):
    """`ativo` é opcional no legado (DEFAULT NULL) — não deve ser tratado
    como inativo."""
    material = Material(descricao="Sem status", situacao="Disponível", id_local=local_casa.id)
    material.ativo = None
    db_session.add(material)
    db_session.commit()

    resposta = client.get("/api/materiais", headers=cabecalho(usuario_assistente))

    assert resposta.json()["total"] == 1


def test_criar_e_buscar_material(client, usuario_assistente, local_casa):
    headers = cabecalho(usuario_assistente)
    resposta = client.post(
        "/api/materiais",
        json={"descricao": "Muletas", "situacao": "Disponível", "id_local": local_casa.id},
        headers=headers,
    )
    assert resposta.status_code == 201
    material_id = resposta.json()["id"]

    resposta = client.get(f"/api/materiais/{material_id}", headers=headers)
    assert resposta.status_code == 200
    assert resposta.json()["descricao"] == "Muletas"


def test_inativar_material(client, usuario_assistente, local_casa):
    headers = cabecalho(usuario_assistente)
    resposta = client.post(
        "/api/materiais",
        json={"descricao": "Cama hospitalar", "situacao": "Disponível", "id_local": local_casa.id},
        headers=headers,
    )
    material_id = resposta.json()["id"]

    resposta = client.delete(f"/api/materiais/{material_id}", headers=headers)
    assert resposta.status_code == 204

    resposta = client.get("/api/materiais", headers=headers)
    assert resposta.json()["total"] == 0


def test_buscar_material_inexistente(client, usuario_assistente):
    resposta = client.get("/api/materiais/999", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 404


def test_alocar_material(client, db_session, usuario_assistente, local_casa):
    bazar = MaterialLocal(nome="Bazar")
    db_session.add(bazar)
    db_session.commit()
    db_session.refresh(bazar)

    headers = cabecalho(usuario_assistente)
    resposta = client.post(
        "/api/materiais",
        json={"descricao": "Andador", "situacao": "Disponível", "id_local": local_casa.id},
        headers=headers,
    )
    material_id = resposta.json()["id"]

    resposta = client.post(
        f"/api/materiais/{material_id}/alocar", json={"id_local": bazar.id}, headers=headers
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["situacao"] == "Alocado"
    assert corpo["id_local"] == bazar.id
    assert corpo["disponivel_emprestimo"] is False


def test_alocar_material_inutilizado_e_rejeitado(client, usuario_assistente, local_casa):
    headers = cabecalho(usuario_assistente)
    resposta = client.post(
        "/api/materiais",
        json={"descricao": "Cadeira", "situacao": "Disponível", "id_local": local_casa.id},
        headers=headers,
    )
    material_id = resposta.json()["id"]
    client.post(f"/api/materiais/{material_id}/inutilizar", json={}, headers=headers)

    resposta = client.post(
        f"/api/materiais/{material_id}/alocar", json={"id_local": local_casa.id}, headers=headers
    )

    assert resposta.status_code == 400


def test_alocar_material_local_inexistente(client, usuario_assistente, local_casa):
    headers = cabecalho(usuario_assistente)
    resposta = client.post(
        "/api/materiais",
        json={"descricao": "Andador", "situacao": "Disponível", "id_local": local_casa.id},
        headers=headers,
    )
    material_id = resposta.json()["id"]

    resposta = client.post(f"/api/materiais/{material_id}/alocar", json={"id_local": 999}, headers=headers)

    assert resposta.status_code == 404


def _emprestar(db_session, usuario, pessoa, materiais, situacao="Pendente", ativo=True):
    emprestimo = Emprestimo(
        id_pessoa=pessoa.id, id_usuario=usuario.id, situacao=situacao, ativo=ativo
    )
    db_session.add(emprestimo)
    db_session.flush()
    db_session.add_all(
        EmprestimoItem(id_emprestimo=emprestimo.id, id_material=m.id, situacao=situacao)
        for m in materiais
    )
    db_session.commit()


def _cenario_de_uso(db_session, usuario, local) -> dict[str, Material]:
    ana, beto, caio = (Pessoa(nome=n, data_nascimento=date(1990, 1, 1)) for n in "ABC")
    andador, cadeira, muletas = (
        Material(descricao=d, situacao="Disponível", id_local=local.id)
        for d in ("Andador", "Cadeira", "Muletas")
    )
    db_session.add_all([ana, beto, caio, andador, cadeira, muletas])
    db_session.commit()

    _emprestar(db_session, usuario, ana, [cadeira], "Devolvido")
    _emprestar(db_session, usuario, ana, [cadeira, muletas])  # a mesma pessoa de novo
    _emprestar(db_session, usuario, beto, [cadeira])
    _emprestar(db_session, usuario, caio, [cadeira, andador], ativo=False)  # excluído
    # O mesmo material duas vezes na mesma ficha (devolvido e emprestado de novo).
    _emprestar(db_session, usuario, beto, [muletas, muletas], "Devolvido")
    _emprestar(db_session, usuario, caio, [muletas])
    return {"andador": andador, "cadeira": cadeira, "muletas": muletas}


def test_lista_conta_pessoas_distintas(client, db_session, usuario_assistente, local_casa):
    _cenario_de_uso(db_session, usuario_assistente, local_casa)

    corpo = client.get("/api/materiais", headers=cabecalho(usuario_assistente)).json()

    assert corpo["total"] == 3
    assert [(m["descricao"], m["pessoas_ajudadas"]) for m in corpo["items"]] == [
        ("Andador", 0),
        ("Cadeira", 2),
        ("Muletas", 3),
    ]


def test_lista_ordena_pelos_mais_usados_e_pagina(
    client, db_session, usuario_assistente, local_casa
):
    _cenario_de_uso(db_session, usuario_assistente, local_casa)

    def pagina(skip):
        corpo = client.get(
            "/api/materiais",
            params={"ordem": "mais_usados", "skip": skip, "take": 2},
            headers=cabecalho(usuario_assistente),
        ).json()
        assert corpo["total"] == 3
        return [m["descricao"] for m in corpo["items"]]

    assert pagina(0) == ["Muletas", "Cadeira"]
    assert pagina(2) == ["Andador"]


def test_lista_conta_numa_consulta_so(client, db_session, usuario_assistente, local_casa):
    _cenario_de_uso(db_session, usuario_assistente, local_casa)
    headers = cabecalho(usuario_assistente)
    db_session.expire_all()
    consultas = []

    def anotar(_conn, _cursor, sql, *_):
        if "emprestimo" in sql:
            consultas.append(sql)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", anotar)
    try:
        client.get("/api/materiais", headers=headers)
    finally:
        event.remove(engine, "before_cursor_execute", anotar)

    assert len([c for c in consultas if "emprestimo_item" in c]) == 1


def test_detalhe_mostra_pessoas_e_emprestimos_sem_nomes(
    client, db_session, usuario_assistente, local_casa
):
    materiais = _cenario_de_uso(db_session, usuario_assistente, local_casa)

    def detalhe(nome):
        return client.get(
            f"/api/materiais/{materiais[nome].id}", headers=cabecalho(usuario_assistente)
        ).json()

    cadeira = detalhe("cadeira")
    assert (cadeira["pessoas_ajudadas"], cadeira["total_emprestimos"]) == (2, 3)
    assert not [campo for campo in cadeira if "nome" in campo or "id_pessoa" in campo]
    muletas = detalhe("muletas")
    assert (muletas["pessoas_ajudadas"], muletas["total_emprestimos"]) == (3, 3)
    andador = detalhe("andador")
    assert (andador["pessoas_ajudadas"], andador["total_emprestimos"]) == (0, 0)


def test_listar_filtra_por_situacao_e_local(client, db_session, usuario_assistente, local_casa):
    bazar = MaterialLocal(nome="Bazar")
    db_session.add(bazar)
    db_session.commit()
    db_session.add_all(
        [
            Material(descricao="A", situacao="Disponível", id_local=local_casa.id),
            Material(descricao="B", situacao="Alocado", id_local=bazar.id),
            Material(descricao="C", situacao="Alocado", id_local=local_casa.id),
        ]
    )
    db_session.commit()

    def nomes(**filtros):
        corpo = client.get(
            "/api/materiais", params=filtros, headers=cabecalho(usuario_assistente)
        ).json()
        assert corpo["total"] == len(corpo["items"])
        return [m["descricao"] for m in corpo["items"]]

    assert nomes(situacao="Alocado") == ["B", "C"]
    assert nomes(id_local=local_casa.id) == ["A", "C"]
    assert nomes(situacao="Alocado", id_local=local_casa.id) == ["C"]


def test_listar_recusa_situacao_desconhecida(client, usuario_assistente):
    resposta = client.get(
        "/api/materiais", params={"situacao": "Baixado"}, headers=cabecalho(usuario_assistente)
    )

    assert resposta.status_code == 422
