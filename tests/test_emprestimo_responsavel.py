import io
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.features.emprestimos import service
from app.features.emprestimos.models import Emprestimo, EmprestimoContrato, EmprestimoItem
from app.features.materiais.models import Material
from app.features.pessoas.models import Pessoa
from tests.caaf import cabecalho
from tests.test_emprestimo_contrato import _assinatura_base64, _criar_emprestimo

# CPFs de exemplo, conhecidos por serem só de teste.
RESPONSAVEL = {
    "nome": "Ana Souza",
    "cpf": "529.982.247-25",
    "telefone": "(42) 90000-0000",
    "endereco": "Rua Teste, 10",
    "parentesco": "Filha",
}
CPF_FINAL_RESPONSAVEL = "4725"
CPF_FINAL_QUEM_USA = "3344"


def _corpo(emprestimo: Emprestimo, **mudancas) -> dict:
    return {
        "id_pessoa": emprestimo.id_pessoa,
        "id_usuario": emprestimo.id_usuario,
        "responsavel": RESPONSAVEL,
        **mudancas,
    }


@pytest.fixture()
def cenario(client, db_session):
    emprestimo, usuario = _criar_emprestimo(db_session)
    headers = cabecalho(usuario)
    url = f"/api/emprestimos/{emprestimo.id}"
    assert client.put(url, json=_corpo(emprestimo), headers=headers).status_code == 200
    return emprestimo, headers, url


@pytest.fixture()
def textos(monkeypatch) -> list[str]:
    """Os parágrafos e as assinaturas que vão para o PDF."""
    escritos: list[str] = []
    monkeypatch.setattr(service.DocumentoPDF, "paragrafo", lambda _, t: escritos.append(t))
    monkeypatch.setattr(
        service.DocumentoPDF, "campo_assinatura", lambda _, t, **__: escritos.append(t)
    )
    return escritos


def _assinar(client, url, headers, **campos):
    return client.post(
        f"{url}/contrato",
        json={"assinatura_png_base64": _assinatura_base64(), **campos},
        headers=headers,
    )


def test_responsavel_aparece_no_detalhe_na_lista_e_na_busca(client, cenario):
    _, headers, url = cenario

    detalhe = client.get(url, headers=headers).json()
    assert detalhe["responsavel"] == {**RESPONSAVEL, "cpf": "52998224725"}

    achado = client.get("/api/emprestimos", params={"busca": "ana sou"}, headers=headers).json()
    assert achado["total"] == 1
    assert achado["items"][0]["nome_pessoa"] == "Maria da Silva"
    assert achado["items"][0]["responsavel_nome"] == "Ana Souza"


def test_emprestimo_sem_responsavel_continua_igual(client, db_session, textos):
    emprestimo, usuario = _criar_emprestimo(db_session)
    headers = cabecalho(usuario)
    url = f"/api/emprestimos/{emprestimo.id}"

    assert client.get(url, headers=headers).json()["responsavel"] is None
    assert _assinar(client, url, headers).status_code == 201

    partes = next(t for t in textos if "COMODATÁRIO" in t)
    assert (
        "**Responsável: Maria da Silva CPF: 11122233344 Endereço - Telefone -** Doravante" in partes
    )
    clausula_1 = next(t for t in textos if t.startswith("1. "))
    assert clausula_1.endswith("por meio do Projeto Empréstimo Solidário.")


@pytest.mark.parametrize(
    "mudanca",
    [{"cpf": "529.982.247-24"}, {"cpf": "111.111.111-11"}, {"cpf": ""}, {"nome": "  "}],
)
def test_responsavel_precisa_de_nome_e_cpf_validos(client, cenario, mudanca):
    emprestimo, headers, url = cenario

    resposta = client.put(
        url, json=_corpo(emprestimo, responsavel={**RESPONSAVEL, **mudanca}), headers=headers
    )

    assert resposta.status_code == 422


def test_alteracao_sem_os_campos_novos_nao_apaga_o_responsavel(client, cenario):
    emprestimo, headers, url = cenario
    corpo = _corpo(emprestimo)
    del corpo["responsavel"]

    assert client.put(url, json=corpo, headers=headers).json()["responsavel"]["nome"] == "Ana Souza"

    limpo = client.put(url, json=_corpo(emprestimo, responsavel=None), headers=headers).json()
    assert limpo["responsavel"] is None


def test_contrato_e_renovacao_citam_responsavel_e_beneficiario(client, cenario, textos):
    _, headers, url = cenario

    assert _assinar(client, url, headers, email="ana__teste@exemplo.org").status_code == 201

    assert textos[0] == "IDENTIFICAÇÃO DO(A) BENEFICIÁRIO: **Maria da Silva**."
    contrato = " ".join(textos)
    assert (
        "**Responsável: Ana Souza (vínculo com o(a) beneficiário(a): Filha) CPF: 52998224725 "
        "Endereço Rua Teste, 10 Telefone (42) 90000-0000 E-mail ana\\__teste@exemplo.org**"
    ) in contrato
    assert "para uso do(a) beneficiário(a) **Maria da Silva**." in contrato
    assert "11122233344" not in contrato
    assert textos[-1] == "Ana Souza - Responsável pelo Empréstimo"

    textos.clear()
    assert _assinar(client, url, headers, tipo="Renovação").status_code == 201
    termo = " ".join(textos)
    assert (
        "e **Ana Souza**, CPF **52998224725**, responsável pelo empréstimo para uso do(a) "
        "beneficiário(a) **Maria da Silva**, referente a"
    ) in termo
    assert textos[-1] == "Ana Souza - Responsável pelo Empréstimo"


def test_quem_assina_nao_muda_depois_do_contrato_assinado(client, db_session, cenario):
    emprestimo, headers, url = cenario
    _assinar(client, url, headers)
    pdf = db_session.scalars(select(EmprestimoContrato)).one().pdf

    for responsavel in (None, {**RESPONSAVEL, "cpf": "111.444.777-35"}):
        resposta = client.put(
            url, json=_corpo(emprestimo, responsavel=responsavel), headers=headers
        )
        assert resposta.status_code == 409

    outro_telefone = {**RESPONSAVEL, "telefone": "(42) 91111-1111"}
    resposta = client.put(url, json=_corpo(emprestimo, responsavel=outro_telefone), headers=headers)
    assert resposta.status_code == 200
    db_session.expire_all()
    assert db_session.scalars(select(EmprestimoContrato)).one().pdf == pdf


def test_link_so_abre_com_o_cpf_do_responsavel(client, db_session, cenario):
    _, headers, url = cenario
    token = client.post(f"{url}/links-assinatura", headers=headers).json()["token"]
    publico = f"/api/assinatura/{token}"
    errado = {"cpf_final": CPF_FINAL_QUEM_USA}
    assinatura = {"assinatura_png_base64": _assinatura_base64()}

    # O CPF de quem usa o material não abre, não mostra e não assina nada.
    for rota, corpo in (
        ("verificar", errado),
        ("previa", errado),
        ("assinar", {**errado, **assinatura}),
    ):
        resposta = client.post(f"{publico}/{rota}", json=corpo)
        assert resposta.status_code == 403
        assert "Maria" not in resposta.text
        assert "Ana" not in resposta.text
    assert db_session.scalars(select(EmprestimoContrato)).all() == []

    certo = {"cpf_final": CPF_FINAL_RESPONSAVEL}
    resumo = client.post(f"{publico}/verificar", json=certo).json()
    assert resumo["nome_pessoa"] == "Ana Souza"
    assert resumo["nome_beneficiario"] == "Maria da Silva"
    assert client.post(f"{publico}/previa", json=certo).content.startswith(b"%PDF")
    corpo = {**certo, **assinatura, "email": "ana@exemplo.org"}
    assert client.post(f"{publico}/assinar", json=corpo).status_code == 201
    assert client.get(url, headers=headers).json()["email_assinante"] == "ana@exemplo.org"


def test_responsavel_basta_quando_quem_usa_nao_tem_cpf(client, db_session, cenario):
    emprestimo, headers, url = cenario
    db_session.get(Pessoa, emprestimo.id_pessoa).cpf = None
    db_session.commit()

    assert client.post(f"{url}/links-assinatura", headers=headers).status_code == 201


@pytest.mark.parametrize("responsavel", [None, {**RESPONSAVEL, "cpf": "111.444.777-35"}])
def test_trocar_quem_assina_cancela_o_link_ja_entregue(client, cenario, responsavel):
    emprestimo, headers, url = cenario
    token = client.post(f"{url}/links-assinatura", headers=headers).json()["token"]

    client.put(url, json=_corpo(emprestimo, observacao="nada a ver"), headers=headers)
    assert client.get(f"/api/assinatura/{token}").status_code == 200

    client.put(url, json=_corpo(emprestimo, responsavel=responsavel), headers=headers)
    assert client.get(f"/api/assinatura/{token}").status_code == 410
    tipos = [h["tipo"] for h in client.get(f"{url}/historico", headers=headers).json()]
    assert tipos.count("Link de assinatura") == 2


def test_filtros_de_vencimento_e_periodo(client, db_session):
    primeiro, usuario = _criar_emprestimo(db_session)
    headers = cabecalho(usuario)
    hoje = date.today()
    base = {"id_pessoa": primeiro.id_pessoa, "id_usuario": usuario.id}
    casos = {
        "vencido": ("Pendente", hoje - timedelta(days=1)),
        "hoje": ("Pendente", hoje),
        "limite": ("Renovado", hoje + timedelta(days=14)),
        "longe": ("Pendente", hoje + timedelta(days=15)),
        "devolvido": ("Devolvido", hoje - timedelta(days=1)),
    }
    for nome, (situacao, devolucao) in casos.items():
        db_session.add(
            Emprestimo(
                **base,
                numero_contrato=nome,
                situacao=situacao,
                data_emprestimo=devolucao - timedelta(days=30),
                data_devolucao=devolucao,
            )
        )
    db_session.commit()

    def listar(**filtros) -> set[str]:
        corpo = client.get("/api/emprestimos", params=filtros, headers=headers).json()
        return {e["numero_contrato"] for e in corpo["items"]}

    assert listar(vencimento="proximo") == {"hoje", "limite"}
    assert listar(vencimento="vencido") == {"vencido"}
    feito_em = hoje - timedelta(days=30)
    assert listar(data_emprestimo_inicio=feito_em, data_emprestimo_fim=feito_em) == {"hoje"}
    assert listar(vencimento="vencido", busca="Maria") == {"vencido"}
    errado = client.get("/api/emprestimos", params={"vencimento": "x"}, headers=headers)
    assert errado.status_code == 422


def test_assinatura_invalida_nao_grava_o_email(client, db_session, cenario):
    emprestimo, headers, url = cenario
    resposta = _assinar(client, url, headers, email="não é e-mail")
    assert resposta.status_code == 422
    db_session.expire_all()
    assert db_session.get(Emprestimo, emprestimo.id).email_assinante is None


def test_pdf_com_responsavel_abre(client, cenario):
    _, headers, url = cenario
    contrato = _assinar(client, url, headers).json()
    pdf = client.get(f"{url}/contratos/{contrato['id']}/pdf", headers=headers).content
    assert io.BytesIO(pdf).read(5) == b"%PDF-"


@pytest.mark.parametrize("termo", ["ana sou", "529.982", "52998224725", "90000-0000"])
def test_pesquisa_geral_acha_por_quem_assina(client, cenario, termo):
    emprestimo, headers, _ = cenario
    lista = client.get("/api/emprestimos", params={"responsavel": termo}, headers=headers).json()
    assert [e["id"] for e in lista["items"]] == [emprestimo.id]


def test_filtro_por_responsavel_ignora_quem_usa_e_material(client, cenario, db_session):
    emprestimo, headers, _ = cenario
    nome = db_session.get(Pessoa, emprestimo.id_pessoa).nome
    for termo in (nome, "outra pessoa", "Ana 5"):
        lista = client.get("/api/emprestimos", params={"responsavel": termo}, headers=headers)
        assert lista.json()["total"] == 0, termo


def test_relatorios_mostram_o_responsavel(client, cenario, db_session, monkeypatch):
    emprestimo, headers, url = cenario
    id_material = db_session.scalar(select(Material.id))
    emprestimo.data_emprestimo = date.today()
    db_session.add(
        EmprestimoItem(id_emprestimo=emprestimo.id, id_material=id_material, situacao="Pendente")
    )
    db_session.commit()
    tabelas = []
    monkeypatch.setattr(
        service.DocumentoPDF, "tabela_relatorio", lambda _, c, linhas, **__: tabelas.append((c, linhas))
    )
    relatorios = (
        "/api/relatorios/emprestimos/pdf?periodo=mensal",
        f"/api/relatorios/historico-material/pdf?id_material={id_material}",
    )

    def coluna():
        tabelas.clear()
        for relatorio in relatorios:
            assert client.get(relatorio, headers=headers).status_code == 200
        return [linhas[0][cabecalho_.index("Responsável")] for cabecalho_, linhas in tabelas]

    assert coluna() == ["Ana Souza - (42) 90000-0000"] * 2
    hoje = date.today().isoformat()
    corpo = _corpo(emprestimo, responsavel=None, data_emprestimo=hoje)
    assert client.put(url, json=corpo, headers=headers).status_code == 200
    assert coluna() == ["-", "-"]


def test_aviso_de_vencimento_traz_o_responsavel(client, cenario, db_session):
    emprestimo, headers, url = cenario
    hoje = date.today().isoformat()
    db_session.add(
        EmprestimoItem(
            id_emprestimo=emprestimo.id,
            id_material=db_session.scalar(select(Material.id)),
            situacao="Pendente",
        )
    )
    db_session.commit()

    def aviso(**mudancas):
        corpo = _corpo(emprestimo, data_devolucao=hoje, **mudancas)
        assert client.put(url, json=corpo, headers=headers).status_code == 200
        (alerta,) = client.get("/api/emprestimos/alertas-vencimento", headers=headers).json()
        return alerta["responsavel_nome"], alerta["responsavel_telefone"]

    assert aviso() == ("Ana Souza", "(42) 90000-0000")
    assert aviso(responsavel=None) == (None, None)
