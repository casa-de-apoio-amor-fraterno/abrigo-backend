from datetime import date, timedelta

import pytest
from sqlalchemy import event

from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.hospitais.models import Hospital
from app.features.materiais.models import Material
from app.features.pessoas.models import Pessoa, PessoaContato
from tests.caaf import cabecalho

CONTATO = {"numero": "42999990000"}


def test_listar_vazio(client, usuario_assistente):
    resposta = client.get("/api/pessoas", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 200
    assert resposta.json() == {"items": [], "total": 0}


def test_listar_exige_login(client):
    resposta = client.get("/api/pessoas")

    assert resposta.status_code == 401


def test_listar_com_busca_por_nome(client, db_session, usuario_assistente):
    db_session.add_all(
        [
            Pessoa(
                nome="Maria da Silva",
                cpf="11111111111",
                data_nascimento=date(1990, 1, 1),
                data_cadastro=date.today(),
            ),
            Pessoa(
                nome="João Souza",
                cpf="22222222222",
                data_nascimento=date(1985, 5, 5),
                data_cadastro=date.today(),
            ),
        ]
    )
    db_session.commit()

    resposta = client.get(
        "/api/pessoas", params={"busca": "maria"}, headers=cabecalho(usuario_assistente)
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["items"][0]["nome"] == "Maria da Silva"


def test_listar_nao_traz_pessoa_inativa(client, db_session, usuario_assistente):
    db_session.add(
        Pessoa(
            nome="Pessoa Inativa",
            data_nascimento=date(1990, 1, 1),
            data_cadastro=date.today(),
            ativo=False,
        )
    )
    db_session.commit()

    resposta = client.get("/api/pessoas", headers=cabecalho(usuario_assistente))

    assert resposta.json()["total"] == 0


def test_listar_com_busca_por_cpf(client, db_session, usuario_assistente):
    db_session.add_all(
        [
            Pessoa(
                nome="Maria da Silva",
                cpf="11111111111",
                data_nascimento=date(1990, 1, 1),
                data_cadastro=date.today(),
            ),
            Pessoa(
                nome="João Souza",
                cpf="22222222222",
                data_nascimento=date(1985, 5, 5),
                data_cadastro=date.today(),
            ),
        ]
    )
    db_session.commit()

    resposta = client.get(
        "/api/pessoas", params={"busca": "2222"}, headers=cabecalho(usuario_assistente)
    )

    assert resposta.status_code == 200
    assert resposta.json()["total"] == 1


def test_criar_pessoa_exige_login(client):
    resposta = client.post(
        "/api/pessoas",
        json={"nome": "Ana Paula", "data_nascimento": "1995-03-20"},
    )
    assert resposta.status_code == 401


def test_criar_e_buscar_pessoa(client, usuario_assistente):
    resposta = client.post(
        "/api/pessoas",
        json={
            "nome": "Ana Paula",
            "cpf": "52998224725",
            "data_nascimento": "1995-03-20",
            "contatos": [CONTATO],
        },
        headers=cabecalho(usuario_assistente),
    )
    assert resposta.status_code == 201
    pessoa_id = resposta.json()["id"]

    resposta = client.get(f"/api/pessoas/{pessoa_id}", headers=cabecalho(usuario_assistente))
    assert resposta.status_code == 200
    assert resposta.json()["nome"] == "Ana Paula"
    assert resposta.json()["telefone_principal"] == CONTATO["numero"]


def test_criar_pessoa_com_contatos_aninhados(client, usuario_assistente):
    resposta = client.post(
        "/api/pessoas",
        json={
            "nome": "Fernanda Melo",
            "data_nascimento": "1990-04-12",
            "contatos": [
                {"numero": "42999990000", "nome_contato": "Fernanda", "principal": True},
                {"numero": "42988880000", "nome_contato": "Vizinha"},
            ],
        },
        headers=cabecalho(usuario_assistente),
    )
    assert resposta.status_code == 201
    pessoa_id = resposta.json()["id"]
    assert resposta.json()["telefone_principal"] == "42999990000"

    resposta = client.get(
        f"/api/pessoas/{pessoa_id}/contatos", headers=cabecalho(usuario_assistente)
    )
    assert resposta.status_code == 200
    contatos = resposta.json()
    assert len(contatos) == 2
    assert {c["numero"] for c in contatos} == {"42999990000", "42988880000"}


def test_criar_pessoa_com_composicao_familiar_aninhada(client, usuario_assistente):
    resposta = client.post(
        "/api/pessoas",
        json={
            "nome": "Carla Souza",
            "data_nascimento": "1988-07-10",
            "contatos": [CONTATO],
            "composicao_familiar": [
                {"nome": "Pedro Souza", "grau_parentesco": "Filho", "idade": "5 anos"}
            ],
        },
        headers=cabecalho(usuario_assistente),
    )
    assert resposta.status_code == 201
    pessoa_id = resposta.json()["id"]

    resposta = client.get(
        f"/api/pessoas/{pessoa_id}/composicao-familiar", headers=cabecalho(usuario_assistente)
    )
    assert resposta.status_code == 200
    membros = resposta.json()
    assert len(membros) == 1
    assert membros[0]["nome"] == "Pedro Souza"


def test_criar_pessoa_com_composicao_familiar_sem_token_retorna_401(client):
    resposta = client.post(
        "/api/pessoas",
        json={
            "nome": "Denise Lima",
            "data_nascimento": "1992-02-02",
            "composicao_familiar": [{"nome": "Filho", "grau_parentesco": "Filho"}],
        },
    )
    assert resposta.status_code == 401


def test_criar_pessoa_com_composicao_familiar_perfil_errado_retorna_403(client, usuario_geral):
    resposta = client.post(
        "/api/pessoas",
        json={
            "nome": "Elis Regina",
            "data_nascimento": "1991-01-01",
            "contatos": [CONTATO],
            "composicao_familiar": [{"nome": "Filho", "grau_parentesco": "Filho"}],
        },
        headers=cabecalho(usuario_geral),
    )
    assert resposta.status_code == 403


def test_contatos_de_pessoa(client, db_session, usuario_assistente):
    headers = cabecalho(usuario_assistente)
    pessoa_id = _pessoa_antiga(db_session, nome="Beatriz").id

    resposta = client.post(
        f"/api/pessoas/{pessoa_id}/contatos",
        json={"numero": "47988132030", "nome_contato": "Esposa", "principal": True},
        headers=headers,
    )
    assert resposta.status_code == 201
    contato_id = resposta.json()["id"]

    resposta = client.post(
        f"/api/pessoas/{pessoa_id}/contatos", json={"numero": "111"}, headers=headers
    )
    assert resposta.status_code == 201

    resposta = client.get(f"/api/pessoas/{pessoa_id}", headers=headers)
    assert resposta.json()["telefone_principal"] == "47988132030"

    resposta = client.get(f"/api/pessoas/{pessoa_id}/contatos", headers=headers)
    assert len(resposta.json()) == 2

    resposta = client.put(
        f"/api/pessoas/{pessoa_id}/contatos/{contato_id}", json={"numero": "222"}, headers=headers
    )
    assert resposta.status_code == 200
    assert resposta.json()["numero"] == "222"

    resposta = client.delete(f"/api/pessoas/{pessoa_id}/contatos/{contato_id}", headers=headers)
    assert resposta.status_code == 204

    resposta = client.get(f"/api/pessoas/{pessoa_id}/contatos", headers=headers)
    assert len(resposta.json()) == 1


def test_contato_de_pessoa_inexistente(client, usuario_assistente):
    headers = cabecalho(usuario_assistente)
    pessoa_id = client.post(
        "/api/pessoas",
        json={"nome": "Carla", "data_nascimento": "1980-01-01", "contatos": [CONTATO]},
        headers=headers,
    ).json()["id"]

    resposta = client.put(
        f"/api/pessoas/{pessoa_id}/contatos/999", json={"numero": "111"}, headers=headers
    )
    assert resposta.status_code == 404

    resposta = client.delete(f"/api/pessoas/{pessoa_id}/contatos/999", headers=headers)
    assert resposta.status_code == 404


def test_buscar_pessoa_inexistente(client, usuario_assistente):
    resposta = client.get("/api/pessoas/999", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 404


def _pessoa_antiga(db_session, **campos) -> Pessoa:
    """Pessoa gravada direto no banco, sem contato, como as que vieram do legado."""
    pessoa = Pessoa(**{"nome": "Antiga", "data_nascimento": date(1950, 1, 1), **campos})
    db_session.add(pessoa)
    db_session.commit()
    return pessoa


def _criar_pessoa(client, usuario_assistente, nome: str = "Foto Teste") -> int:
    resposta = client.post(
        "/api/pessoas",
        json={"nome": nome, "data_nascimento": "1990-01-01", "contatos": [CONTATO]},
        headers=cabecalho(usuario_assistente),
    )
    return resposta.json()["id"]


def test_pessoa_sem_foto_tem_tem_foto_falso(client, usuario_assistente):
    pessoa_id = _criar_pessoa(client, usuario_assistente)

    resposta = client.get(f"/api/pessoas/{pessoa_id}", headers=cabecalho(usuario_assistente))

    assert resposta.json()["tem_foto"] is False


def test_obter_foto_inexistente_retorna_404(client, usuario_assistente):
    pessoa_id = _criar_pessoa(client, usuario_assistente)

    resposta = client.get(f"/api/pessoas/{pessoa_id}/foto", headers=cabecalho(usuario_assistente))

    assert resposta.status_code == 404


def test_salvar_e_obter_foto(client, usuario_assistente):
    headers = cabecalho(usuario_assistente)
    pessoa_id = _criar_pessoa(client, usuario_assistente)
    conteudo = b"conteudo-fake-de-imagem"

    resposta = client.put(
        f"/api/pessoas/{pessoa_id}/foto",
        files={"arquivo": ("foto.jpg", conteudo, "image/jpeg")},
        headers=headers,
    )
    assert resposta.status_code == 200
    assert resposta.json()["tem_foto"] is True

    resposta = client.get(f"/api/pessoas/{pessoa_id}/foto", headers=headers)
    assert resposta.status_code == 200
    assert resposta.headers["content-type"] == "image/jpeg"
    assert resposta.content == conteudo


def test_salvar_foto_formato_nao_suportado(client, usuario_assistente):
    pessoa_id = _criar_pessoa(client, usuario_assistente)

    resposta = client.put(
        f"/api/pessoas/{pessoa_id}/foto",
        files={"arquivo": ("foto.gif", b"abc", "image/gif")},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 400


def test_salvar_foto_maior_que_limite(client, usuario_assistente):
    pessoa_id = _criar_pessoa(client, usuario_assistente)
    conteudo_grande = b"a" * (5 * 1024 * 1024 + 1)

    resposta = client.put(
        f"/api/pessoas/{pessoa_id}/foto",
        files={"arquivo": ("foto.jpg", conteudo_grande, "image/jpeg")},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 400


def test_remover_foto(client, usuario_assistente):
    headers = cabecalho(usuario_assistente)
    pessoa_id = _criar_pessoa(client, usuario_assistente)
    client.put(
        f"/api/pessoas/{pessoa_id}/foto",
        files={"arquivo": ("foto.jpg", b"conteudo", "image/jpeg")},
        headers=headers,
    )

    resposta = client.delete(f"/api/pessoas/{pessoa_id}/foto", headers=headers)
    assert resposta.status_code == 204

    resposta = client.get(f"/api/pessoas/{pessoa_id}", headers=headers)
    assert resposta.json()["tem_foto"] is False


@pytest.mark.parametrize("extra", [{}, {"contatos": []}])
def test_criar_pessoa_sem_contato_e_recusado(client, db_session, usuario_assistente, extra):
    resposta = client.post(
        "/api/pessoas",
        json={"nome": "Sem Contato", "data_nascimento": "1990-01-01", **extra},
        headers=cabecalho(usuario_assistente),
    )

    assert resposta.status_code == 422
    assert [e["msg"] for e in resposta.json()["detail"]] == ["Informe ao menos um contato."]
    assert db_session.query(Pessoa).count() == 0


@pytest.mark.parametrize("numero", ["", "   ", "9" * 61])
def test_numero_de_contato_invalido_e_recusado(client, usuario_assistente, numero):
    headers = cabecalho(usuario_assistente)
    dados = {"nome": "Ana", "data_nascimento": "1990-01-01", "contatos": [{"numero": numero}]}
    assert client.post("/api/pessoas", json=dados, headers=headers).status_code == 422

    url = f"/api/pessoas/{_criar_pessoa(client, usuario_assistente)}/contatos"
    contato_id = client.get(url, headers=headers).json()[0]["id"]
    assert client.post(url, json={"numero": numero}, headers=headers).status_code == 422
    assert (
        client.put(f"{url}/{contato_id}", json={"numero": numero}, headers=headers).status_code
        == 422
    )


def test_ultimo_contato_nao_pode_ser_removido(client, usuario_assistente):
    headers = cabecalho(usuario_assistente)
    url = f"/api/pessoas/{_criar_pessoa(client, usuario_assistente)}/contatos"
    primeiro = client.get(url, headers=headers).json()[0]["id"]

    resposta = client.delete(f"{url}/{primeiro}", headers=headers)
    assert resposta.status_code == 409
    assert "único contato" in resposta.json()["detail"]
    assert len(client.get(url, headers=headers).json()) == 1

    client.post(url, json={"numero": "42988880000"}, headers=headers)
    assert client.delete(f"{url}/{primeiro}", headers=headers).status_code == 204


def test_pessoa_antiga_sem_contato_abre_e_so_salva_depois_de_ganhar_um(
    client, db_session, usuario_assistente
):
    headers = cabecalho(usuario_assistente)
    url = f"/api/pessoas/{_pessoa_antiga(db_session).id}"
    dados = {"nome": "Antiga Corrigida", "data_nascimento": "1950-01-01"}

    assert client.get(url, headers=headers).json()["telefone_principal"] is None
    assert client.get("/api/pessoas", headers=headers).json()["total"] == 1

    resposta = client.put(url, json=dados, headers=headers)
    assert resposta.status_code == 409
    assert resposta.json()["detail"] == "Informe ao menos um contato antes de salvar."
    assert client.get(url, headers=headers).json()["nome"] == "Antiga"

    assert client.post(f"{url}/contatos", json=CONTATO, headers=headers).status_code == 201
    resposta = client.put(url, json=dados, headers=headers)
    assert resposta.status_code == 200
    assert resposta.json()["nome"] == "Antiga Corrigida"


def test_cartao_sus_fica_fora_da_api_e_salvar_nao_apaga_o_valor(
    client, db_session, usuario_assistente
):
    headers = cabecalho(usuario_assistente)
    pessoa = _pessoa_antiga(db_session, cartao_sus="700000000000000")
    db_session.add(PessoaContato(id_pessoa=pessoa.id, numero="42999990000"))
    db_session.commit()
    url = f"/api/pessoas/{pessoa.id}"

    assert "cartao_sus" not in client.get(url, headers=headers).json()
    for extra in ({}, {"cartao_sus": None}, {"cartao_sus": "outro"}):
        resposta = client.put(
            url, json={"nome": "Nova", "data_nascimento": "1950-01-01", **extra}, headers=headers
        )
        assert resposta.status_code == 200
        assert "cartao_sus" not in resposta.json()

    db_session.expire_all()
    assert db_session.get(Pessoa, pessoa.id).cartao_sus == "700000000000000"


def _emprestar(db_session, id_local, pessoa, itens, **campos) -> Emprestimo:
    """`itens`: pares (descrição do material, situação do item)."""
    emprestimo = Emprestimo(id_pessoa=pessoa.id, id_usuario=1, situacao="Pendente", **campos)
    db_session.add(emprestimo)
    db_session.flush()
    for descricao, situacao in itens:
        material = Material(
            descricao=descricao,
            numero_patrimonio=f"P-{descricao}",
            situacao="Emprestado",
            id_local=id_local,
        )
        db_session.add(material)
        db_session.flush()
        db_session.add(
            EmprestimoItem(id_emprestimo=emprestimo.id, id_material=material.id, situacao=situacao)
        )
    db_session.commit()
    return emprestimo


def test_listar_traz_emprestimos_em_aberto(client, db_session, usuario_assistente, local_casa):
    hoje = date.today()
    com = _pessoa_antiga(db_session, nome="Com")
    sem = _pessoa_antiga(db_session, nome="Sem")
    no_prazo = _emprestar(
        db_session,
        local_casa.id,
        com,
        [("Cama", "Pendente"), ("Muleta", "Devolvido"), ("Andador", None)],
        data_emprestimo=hoje,
        data_devolucao=hoje,
    )
    vencido = _emprestar(
        db_session,
        local_casa.id,
        com,
        [("Cadeira", "Renovado")],
        data_devolucao=hoje - timedelta(days=1),
    )
    sem_prazo = _emprestar(db_session, local_casa.id, com, [("Tipoia", "Pendente")])
    # Não contam: tudo devolvido, inativo e sem itens.
    _emprestar(db_session, local_casa.id, sem, [("Bengala", "Devolvido")])
    _emprestar(db_session, local_casa.id, sem, [("Colchão", "Pendente")], ativo=False)
    _emprestar(db_session, local_casa.id, sem, [])
    headers = cabecalho(usuario_assistente)

    itens = {p["nome"]: p for p in client.get("/api/pessoas", headers=headers).json()["items"]}

    assert itens["Sem"]["emprestimos_abertos"] == []
    abertos = itens["Com"]["emprestimos_abertos"]
    assert [(e["id"], e["vencido"]) for e in abertos] == [
        (vencido.id, True),
        (no_prazo.id, False),
        (sem_prazo.id, False),
    ]
    assert abertos[1] == {
        "id": no_prazo.id,
        "data_emprestimo": hoje.isoformat(),
        "data_devolucao": hoje.isoformat(),
        "vencido": False,
        "itens": [
            {"descricao_material": "Cama", "numero_patrimonio": "P-Cama"},
            {"descricao_material": "Andador", "numero_patrimonio": "P-Andador"},
        ],
    }

    corpo = client.get(
        "/api/pessoas", params={"com_emprestimo_aberto": True}, headers=headers
    ).json()
    assert corpo["total"] == 1
    assert [p["nome"] for p in corpo["items"]] == ["Com"]


def test_listar_nao_faz_uma_consulta_por_linha(client, db_session, usuario_assistente, local_casa):
    headers = cabecalho(usuario_assistente)
    id_local = local_casa.id

    def contar_consultas() -> int:
        consultas = []

        def anotar(_conexao, _cursor, sql, *_):
            consultas.append(sql)

        # Sem isto, objetos já carregados na sessão do teste esconderiam consultas.
        db_session.expunge_all()
        engine = db_session.get_bind()
        event.listen(engine, "before_cursor_execute", anotar)
        try:
            assert client.get("/api/pessoas", headers=headers).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", anotar)
        return len(consultas)

    def criar_com_emprestimo(nome: str) -> None:
        pessoa = _pessoa_antiga(db_session, nome=nome)
        db_session.add(PessoaContato(id_pessoa=pessoa.id, numero="42999990000"))
        _emprestar(db_session, id_local, pessoa, [(f"Cama {nome}", "Pendente")])

    client.get("/api/pessoas", headers=headers)
    criar_com_emprestimo("A")
    com_uma = contar_consultas()
    for i in range(10):
        criar_com_emprestimo(f"B{i}")

    assert contar_consultas() == com_uma


def test_filtrar_por_periodo_de_cadastro(client, db_session, usuario_assistente):
    for nome, dia in [("A", date(2026, 1, 1)), ("B", date(2026, 1, 31)), ("C", None)]:
        _pessoa_antiga(db_session, nome=nome, data_cadastro=dia)

    def nomes(**params) -> list[str]:
        resposta = client.get("/api/pessoas", params=params, headers=cabecalho(usuario_assistente))
        return [p["nome"] for p in resposta.json()["items"]]

    assert nomes() == ["A", "B", "C"]
    assert nomes(cadastro_inicio="2026-01-02") == ["B"]
    assert nomes(cadastro_fim="2026-01-31") == ["A", "B"]
    assert nomes(cadastro_inicio="2026-01-01", cadastro_fim="2026-01-01") == ["A"]


def test_filtrar_sem_contato(client, db_session, usuario_assistente):
    _criar_pessoa(client, usuario_assistente)
    _pessoa_antiga(db_session)

    corpo = client.get(
        "/api/pessoas", params={"sem_contato": True}, headers=cabecalho(usuario_assistente)
    ).json()

    assert [p["nome"] for p in corpo["items"]] == ["Antiga"]


@pytest.mark.parametrize(
    ("busca", "esperado"),
    [
        ("111.222", ["Ana 2"]),
        ("(42) 98888", ["Bia"]),
        ("ana 2", ["Ana 2"]),
        ("bia 2", []),
        ("-", []),
    ],
)
def test_busca_por_cpf_e_telefone_ignora_a_pontuacao(
    client, db_session, usuario_assistente, busca, esperado
):
    _pessoa_antiga(db_session, nome="Ana 2", cpf="11122233344")
    bia = _pessoa_antiga(db_session, nome="Bia")
    db_session.add(PessoaContato(id_pessoa=bia.id, numero="42 9.8888-0000"))
    db_session.commit()

    corpo = client.get(
        "/api/pessoas", params={"busca": busca}, headers=cabecalho(usuario_assistente)
    ).json()

    assert [p["nome"] for p in corpo["items"]] == esperado


def test_salvar_a_pessoa_nao_apaga_o_hospital(client, db_session, usuario_assistente):
    hospital = Hospital(nome="Hospital Teste", ativo=True)
    db_session.add(hospital)
    db_session.flush()
    pessoa = _pessoa_antiga(
        db_session, id_hospital=hospital.id, contatos=[PessoaContato(numero="42999990000")]
    )
    dados = {"nome": "Novo Nome", "data_nascimento": "1950-01-01", "id_hospital": None}
    resposta = client.put(
        f"/api/pessoas/{pessoa.id}", json=dados, headers=cabecalho(usuario_assistente)
    )
    assert resposta.status_code == 200
    assert (resposta.json()["nome"], resposta.json()["id_hospital"]) == ("Novo Nome", hospital.id)


def test_cpf_e_guardado_sem_pontuacao(client, usuario_assistente):
    dados = {"nome": "Ana", "data_nascimento": "1990-01-01", "contatos": [CONTATO]}
    h = cabecalho(usuario_assistente)
    resposta = client.post("/api/pessoas", json={**dados, "cpf": " 529.982.247-25 "}, headers=h)
    assert (resposta.status_code, resposta.json()["cpf"]) == (201, "52998224725")
    url = f"/api/pessoas/{resposta.json()['id']}"
    assert client.put(url, json={**dados, "cpf": "111.444.777-35"}, headers=h).json()["cpf"] == (
        "11144477735"
    )
    assert client.put(url, json={**dados, "cpf": "529.982.247-255"}, headers=h).status_code == 422
    assert client.put(url, json={**dados, "cpf": " "}, headers=h).json()["cpf"] is None
