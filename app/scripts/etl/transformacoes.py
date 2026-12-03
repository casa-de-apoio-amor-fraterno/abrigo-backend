"""Funções puras de transformação de linhas do MySQL legado (`sgf_abrigo`)
para o formato aceito pelos models novos (Postgres).

Isoladas de qualquer conexão de banco de propósito — recebem e devolvem
`dict`, o que permite testar cada regra de conversão sem MySQL nem Postgres
reais rodando. A orquestração de leitura/escrita fica em
`app/scripts/etl_migracao.py`.

Ver `docs/migracao-postgres.md` e `docs/atividades.md` (achado 4) para o
raciocínio por trás de cada conversão.
"""

import re
from datetime import date, datetime, timedelta

# Separadores usados no dado real pra emendar mais de um telefone no mesmo
# campo de texto livre (ver achado na investigação de docs/atividades.md,
# seção Contatos): 2+ espaços seguidos, "/", " ou ", ";" ou quebra de linha.
_SEPARADOR_MULTIPLOS_CONTATOS = re.compile(r"\s{2,}|/|\bou\b|\n|;", re.IGNORECASE)

# Um "trecho de número": começa e termina em dígito/parêntese, com pelo
# menos 7 caracteres no meio (dígitos, espaço, hífen, ponto, parênteses) —
# suficiente pra casar tanto "42-98818-3580" quanto "999500588" sem casar
# uma palavra solta.
_TRECHO_NUMERO = re.compile(r"[()\d][()\d\s.\-]{5,}\d")

_PALAVRAS_RUIDO_CONTATO = {"ou", "e", "p/", "contato", "-", "recado", "p", "pra", "para", "com", "de"}


def _somente_digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto)


def parse_contatos(texto_bruto: str | None) -> list[dict]:
    """Separa o campo `telefone` legado (texto livre, sem estrutura — ver
    `app/features/pessoas/pessoa.legacy.md`, seção Contatos) numa lista de
    contatos estruturados (`numero`/`nome_contato`/`observacao`/`principal`).

    Heurística **best-effort**, não perfeita — o dado real mistura números
    múltiplos, nome de quem atende e observações no mesmo campo de forma
    ambígua demais pra um parser 100% confiável (ex.: "Sidney
    42-98818-3580   Esposa 98827-3809"). Quando um trecho não parece
    conter um número de telefone reconhecível, ele **não é descartado** —
    vira um contato com o texto original inteiro e uma observação
    sinalizando revisão manual, pra nunca perder informação silenciosamente
    na migração.
    """
    if not texto_bruto or not texto_bruto.strip():
        return []

    segmentos = [s.strip(" ,;-") for s in _SEPARADOR_MULTIPLOS_CONTATOS.split(texto_bruto)]
    segmentos = [s for s in segmentos if s]
    if not segmentos:
        segmentos = [texto_bruto.strip()]

    contatos: list[dict] = []
    for segmento in segmentos:
        casamento = _TRECHO_NUMERO.search(segmento)
        digitos = _somente_digitos(casamento.group()) if casamento else ""
        if casamento and 8 <= len(digitos) <= 11:
            numero = casamento.group().strip(" -")
            resto = (segmento[: casamento.start()] + segmento[casamento.end() :]).strip(" -,;")
            nome_contato = resto if resto and resto.lower() not in _PALAVRAS_RUIDO_CONTATO else None
            contatos.append({"numero": numero, "nome_contato": nome_contato, "observacao": None})
        else:
            contatos.append(
                {
                    "numero": segmento,
                    "nome_contato": None,
                    "observacao": (
                        "Não foi possível separar automaticamente na migração "
                        "(campo de texto livre do legado) — revisar."
                    ),
                }
            )

    for indice, contato in enumerate(contatos):
        contato["principal"] = indice == 0

    return contatos


def sim_nao_para_bool(valor: str | None) -> bool | None:
    """Converte o padrão legado `varchar(3)` 'Sim'/'Não' pra `bool`.

    Qualquer coisa que não seja exatamente 'Sim' (case-insensitive, com
    espaços nas pontas — o dado real tem valores como `'APMI '`) vira
    `False`; `None`/string vazia permanece `None` — ver achado 4 de
    `docs/atividades.md`.
    """
    if valor is None:
        return None
    valor_normalizado = valor.strip()
    if not valor_normalizado:
        return None
    return valor_normalizado.lower() == "sim"


def data_zerada_para_none(valor: str | date | datetime | None) -> date | None:
    """Trata a data zerada do MySQL (`'0000-00-00'`), que não existe no
    Postgres — mapeada pra `NULL` (sentinela documentada, não uma data
    real). Ver docs/migracao-postgres.md.
    """
    if valor is None:
        return None
    if isinstance(valor, datetime):
        valor = valor.date()
    if isinstance(valor, date):
        if valor == date(1, 1, 1) or valor.year == 0:
            return None
        return valor

    texto = valor.strip()
    if not texto or texto.startswith("0000-00-00"):
        return None
    return date.fromisoformat(texto[:10])


def datetime_zerado_para_none(valor: str | datetime | None) -> datetime | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        if valor.year == 0:
            return None
        return valor

    texto = valor.strip()
    if not texto or texto.startswith("0000-00-00"):
        return None
    return datetime.fromisoformat(texto)


def texto_ou_none(valor: str | None) -> str | None:
    """Normaliza string vazia pra `None` (o dump tem muitos `''` em vez de
    `NULL` em campos de texto livre) — sem alterar o conteúdo real (não
    faz `strip()`, pra não perder espaços que fazem parte do dado, como
    `'APMI '`)."""
    if valor is None:
        return None
    return valor if valor != "" else None


_TEMPO_ESTADIA_COM_UNIDADE = re.compile(r"^(\d+)\s*(dias?|noites?|horas?)$", re.IGNORECASE)
_TEMPO_ESTADIA_SO_NUMERO = re.compile(r"^\d+$")
_UNIDADE_TEMPO_ESTADIA = {
    "dia": "dias",
    "dias": "dias",
    "noite": "noites",
    "noites": "noites",
    "hora": "horas",
    "horas": "horas",
}


def parse_tempo_estadia(texto_bruto: str | None) -> tuple[int | None, str | None]:
    """Extrai `(valor, unidade)` do texto livre legado `tempo_estadia`
    quando o formato é reconhecível ("N dia(s)/noite(s)/hora(s)", ou só um
    número, tratado como dias — unidade predominante no dado real).

    Best-effort, mesmo espírito de `parse_contatos`: o campo também foi
    usado às vezes pra observação (`'não pernoitou'`, `'troca de quarto'`
    etc. — ver `app/features/estadias/estadia.legacy.md`). Quando não casa
    com nenhum padrão, devolve `(None, None)` sem tentar adivinhar — o
    texto original continua preservado em `tempo_estadia` pra auditoria.
    """
    if not texto_bruto:
        return None, None

    texto = texto_bruto.strip()
    if not texto:
        return None, None

    casamento = _TEMPO_ESTADIA_COM_UNIDADE.match(texto)
    if casamento:
        return int(casamento.group(1)), _UNIDADE_TEMPO_ESTADIA[casamento.group(2).lower()]

    if _TEMPO_ESTADIA_SO_NUMERO.match(texto):
        return int(texto), "dias"

    return None, None


def transformar_estado(linha: dict) -> dict:
    return {"id": linha["id_estado"], "nome": linha["nome"], "uf": linha["uf"]}


def transformar_hospital(linha: dict) -> dict:
    return {
        "id": linha["id_hospital"],
        "nome": linha["nome"],
        "ativo": sim_nao_para_bool(linha["ativo"]),
    }


def transformar_municipio(linha: dict) -> dict:
    return {
        "id": linha["id_municipio"],
        "nome": linha["nome"],
        "id_estado": linha["id_estado"],
    }


def transformar_quarto(linha: dict) -> dict:
    # `leito` é varchar sujo no legado (ex.: '2 leitos', '00003', '04') —
    # extrai só os dígitos e converte pra int, mesma regra da migração
    # 0016_quarto_leito_integer (ver quarto.legacy.md).
    return {
        "id": linha["id_quarto"],
        "descricao": texto_ou_none(linha["descricao"]),
        "numero": linha["numero"],
        "leito": int(_somente_digitos(linha["leito"])),
        "ativo": sim_nao_para_bool(linha["ativo"]),
    }


def transformar_usuario(linha: dict) -> dict:
    """`senha` migra como texto plano — o backend já trata isso (login com
    migração preguiçosa pro hash). Rodar
    `python -m app.scripts.hash_senhas_pendentes --confirmar` logo depois
    do ETL pra não deixar texto plano no banco novo (ver
    docs/migracao-postgres.md)."""
    return {
        "id": linha["id_usuario"],
        "login": linha["login"],
        "nome": linha["nome"],
        "perfil": linha["perfil"],
        "ativo": sim_nao_para_bool(linha["ativo"]),
        "senha": texto_ou_none(linha["senha"]),
        "senha_hash": None,
        # senha do legado: texto plano e muitas vezes igual ao login
        "trocar_senha": True,
    }


def transformar_pessoa(linha: dict) -> dict:
    """`tipo` **não é copiado** — descartado deliberadamente (ver
    `app/features/pessoas/pessoa.legacy.md`). É lido só pra apoiar a
    reconciliação de `acompanhamento` em `estadia_acompanhante`
    (`app/scripts/etl/reconciliacao.py`), não persistido em `Pessoa`."""
    return {
        "id": linha["id_pessoa"],
        "nome": linha["nome"],
        "data_nascimento": data_zerada_para_none(linha["data_nascimento"]),
        "rg": texto_ou_none(linha["rg"]),
        "cpf": texto_ou_none(linha["cpf"]),
        "profissao": texto_ou_none(linha["profissao"]),
        "cartao_sus": texto_ou_none(linha["cartao_sus"]),
        "endereco": texto_ou_none(linha["endereco"]),
        "ponto_referencia": texto_ou_none(linha["ponto_referencia"]),
        "id_hospital": linha["id_hospital"],
        "id_municipio": linha["id_municipio"],
        "id_estado": linha["id_estado"],
        "observacao": texto_ou_none(linha["observacao"]),
        "acompanhamento_social": texto_ou_none(linha["acompanhamento_social"]),
        "data_cadastro": data_zerada_para_none(linha["data_cadastro"]),
        "ativo": sim_nao_para_bool(linha["ativo"]),
    }


def transformar_voluntario(linha: dict) -> dict:
    return {
        "id": linha["id_voluntario"],
        "nome": linha["nome"],
        "setor": texto_ou_none(linha["setor"]),
        "data_nascimento": data_zerada_para_none(linha["data_nascimento"]),
        "estado_civil": texto_ou_none(linha["estado_civil"]),
        "cpf": texto_ou_none(linha["cpf"]),
        "endereco": texto_ou_none(linha["endereco"]),
        "formacao": texto_ou_none(linha["formacao"]),
        "observacao": texto_ou_none(linha["observacao"]),
        "ativo": sim_nao_para_bool(linha["ativo"]),
    }


def transformar_material(linha: dict) -> dict:
    # Situação fechada em 2026-09-26 (ver app/features/materiais/schemas.py,
    # SituacaoMaterial) — mesma regra de conversão da migração Alembic 0026,
    # aplicada aqui pra quem reimportar do legado depois dessa mudança.
    # "local" continua textual: `_carregar_materiais`, em etl_migracao.py,
    # resolve pro `id_local` (FK) depois de seedar `material_local`.
    situacao_legado = linha["situacao"]
    local_legado = linha["local"]
    if situacao_legado == "Baixado":
        situacao = "Inutilizado"
    elif situacao_legado == "Disponível" and local_legado != "Casa":
        situacao = "Alocado"
    else:
        situacao = situacao_legado

    return {
        "id": linha["id_material"],
        "descricao": linha["descricao"],
        "numero_patrimonio": texto_ou_none(linha["codigo_identificacao"]),
        "disponivel_emprestimo": sim_nao_para_bool(linha["disponivel_emprestimo"]) or False,
        "situacao": situacao,
        "local": local_legado,
        "observacao": texto_ou_none(linha["observacao"]),
        "ativo": sim_nao_para_bool(linha["ativo"]),
        "motivo_baixa": texto_ou_none(linha["motivo_baixa"]),
    }


def transformar_estadia(linha: dict) -> dict:
    tempo_estadia_valor, tempo_estadia_unidade = parse_tempo_estadia(linha["tempo_estadia"])
    return {
        "id": linha["id_estadia"],
        "id_pessoa": linha["id_pessoa"],
        "id_quarto": linha["id_quarto"],
        "id_usuario": linha["id_usuario"],
        "data_entrada": datetime_zerado_para_none(linha["data_entrada"]),
        "data_saida": datetime_zerado_para_none(linha["data_saida"]),
        "tempo_estadia": texto_ou_none(linha["tempo_estadia"]),
        "tempo_estadia_valor": tempo_estadia_valor,
        "tempo_estadia_unidade": tempo_estadia_unidade,
        "tipo_pessoa": linha["tipo_pessoa"] or "Paciente",
        "situacao": linha["situacao"],
        "observacao": texto_ou_none(linha["observacao"]),
        "ativo": sim_nao_para_bool(linha["ativo"]),
    }


def transformar_estadia_acompanhante(linha: dict) -> dict:
    return {
        "id": linha["id_estadia_acompanhante"],
        "id_estadia": linha["id_estadia"],
        "id_pessoa": linha["id_pessoa"],
        "data_entrada": datetime_zerado_para_none(linha["data_entrada"]),
        "data_saida": datetime_zerado_para_none(linha["data_saida"]),
        "grau_parentesco": texto_ou_none(linha["grau_parentesco"]),
    }


def transformar_emprestimo(linha: dict) -> dict:
    # `data_emprestimo`/`data_devolucao`/`data_devolucao_efetiva` não vêm
    # daqui — o legado guarda essas datas por item (`emprestimo_item`), não
    # no cabeçalho. `etl_migracao._preencher_datas_emprestimo` popula essas
    # 3 colunas depois de carregar `emprestimo_item`, escolhendo o item de
    # maior peso (maior `data_devolucao - data_emprestimo`) por empréstimo
    # — mesma regra da migração `0029` (ver seu docstring).
    return {
        "id": linha["id_emprestimo"],
        "id_pessoa": linha["id_pessoa"],
        "id_usuario": linha["id_usuario"],
        "situacao": linha["situacao"],
        "numero_contrato": texto_ou_none(linha["numero_contrato"]),
        "observacao": texto_ou_none(linha["observacao"]),
        "ativo": sim_nao_para_bool(linha["ativo"]) if linha["ativo"] is not None else True,
    }


def transformar_emprestimo_item(linha: dict) -> dict:
    return {
        "id": linha["id_emprestimo_item"],
        "id_emprestimo": linha["id_emprestimo"],
        "id_material": linha["id_material"],
        "situacao": texto_ou_none(linha["situacao"]),
        "renovacao": texto_ou_none(linha["renovacao"]),
    }


def datas_emprestimo_por_peso(linhas_emprestimo_item: list[dict]) -> dict[int, dict]:
    """Escolhe, pra cada `id_emprestimo`, as datas do item de maior peso —
    aquele cujo intervalo `data_devolucao - data_emprestimo` é o maior
    entre os itens do mesmo empréstimo (item de 40 dias vence sobre um de
    20, por exemplo). Itens sem as duas datas contam como peso mínimo;
    empate desempata pelo maior `id_emprestimo_item` (item mais recente).
    Usado por `etl_migracao` pra preencher `Emprestimo.data_emprestimo`/
    `data_devolucao`/`data_devolucao_efetiva` a partir de `emprestimo_item`
    (mesma regra da migração `0029`, aplicada aqui pro dado ainda no
    MySQL legado)."""

    def peso(linha: dict) -> tuple[int, date, int]:
        inicio = data_zerada_para_none(linha["data_emprestimo"])
        termino = data_zerada_para_none(linha["data_devolucao"])
        if inicio and termino:
            return (1, termino - inicio, linha["id_emprestimo_item"])
        return (0, timedelta(0), linha["id_emprestimo_item"])

    escolhidos: dict[int, dict] = {}
    for linha in linhas_emprestimo_item:
        id_emprestimo = linha["id_emprestimo"]
        atual = escolhidos.get(id_emprestimo)
        if atual is None or peso(linha) > peso(atual):
            escolhidos[id_emprestimo] = linha

    return {
        id_emprestimo: {
            "data_emprestimo": data_zerada_para_none(linha["data_emprestimo"]),
            "data_devolucao": data_zerada_para_none(linha["data_devolucao"]),
            "data_devolucao_efetiva": (
                data_zerada_para_none(linha["data_devolucao"])
                if texto_ou_none(linha["situacao"]) == "Devolvido"
                else None
            ),
        }
        for id_emprestimo, linha in escolhidos.items()
    }


def transformar_avaliacao_social(linha: dict) -> dict:
    """`casos_cancer_familia` **não** vira boolean — é `text` no legado,
    não `varchar(3)` como os outros campos Sim/Não desta tabela (ver
    `app/features/avaliacao_social/avaliacao_social.legacy.md`)."""
    return {
        "id": linha["id_avaliacao_social"],
        "id_pessoa": linha["id_pessoa"],
        "fumante": sim_nao_para_bool(linha["fumante"]),
        "residencia": texto_ou_none(linha["residencia"]),
        "energia_eletrica": sim_nao_para_bool(linha["energia_eletrica"]),
        "agua_encanada": sim_nao_para_bool(linha["agua_encanada"]),
        "tipo_construcao": texto_ou_none(linha["tipo_construcao"]),
        "renda_mensal_familiar": texto_ou_none(linha["renda_mensal_familiar"]),
        "quantas_pessoas_contribuem_formacao_renda": texto_ou_none(
            linha["quantas_pessoas_contribuem_formacao_renda"]
        ),
        "alguem_recebe_beneficio_previdenciario_governo": texto_ou_none(
            linha["alguem_recebe_beneficio_previdenciario_governo"]
        ),
        "diagnostico": texto_ou_none(linha["diagnostico"]),
        "tratamento_realizado": texto_ou_none(linha["tratamento_realizado"]),
        "casos_cancer_familia": texto_ou_none(linha["casos_cancer_familia"]),
        "necessita_medicamento_uso_continuo": sim_nao_para_bool(
            linha["necessita_medicamento_uso_continuo"]
        ),
        "medicamento_disponibilizado_sus": sim_nao_para_bool(
            linha["medicamento_disponibilizado_sus"]
        ),
        "custo_mensal_medicamento": texto_ou_none(linha["custo_mensal_medicamento"]),
        "alimentacao_especifica": texto_ou_none(linha["alimentacao_especifica"]),
        "equipamento_para_locomocao": texto_ou_none(linha["equipamento_para_locomocao"]),
        "data_movimento": datetime_zerado_para_none(linha["data_movimento"]),
    }


# Mesmo mapeamento da migração 0023
# (alembic/versions/0023_composicao_familiar_grau_parentesco_enum.py),
# duplicado aqui de propósito: migrações do Alembic são fotos congeladas
# do banco num ponto no tempo e não devem importar código da aplicação,
# que pode mudar depois. Se uma reimportar do dump legado (`sgf_abrigo`)
# rodar de novo, o ETL precisa devolver a mesma lista fechada de
# `GrauParentesco` (app/features/composicao_familiar/models.py) que a
# migração já normalizou pro dado existente — senão a reimportação
# desfaz a normalização. Ver a docstring da migração 0023 pro raciocínio
# completo por trás de cada variação.
_MAPA_GRAU_PARENTESCO: dict[str, list[str]] = {
    "Pai": ["pai", "genitor"],
    "Mãe": [
        "mae",
        "mãe",
        "genitora",
        "gernitora",
        "mãe de criação",
        "mãe/sogra",
        "genitora de jessica bona",
    ],
    "Filho": ["filho", "filho/enteado", "filho/neto"],
    "Filha": [
        "filha",
        "filha adotiva",
        "filha cuidadora",
        "filha de criação",
        "filha/enteada",
        "filha/neta",
    ],
    "Esposo": ["esposo", "marido", "marido/dirlane"],
    "Esposa": ["esposa", "espoosa", "esposa/nora"],
    "Companheiro": ["companheiro"],
    "Companheira": ["companheira"],
    "Namorado": ["namorado"],
    "Namorada": ["namorada"],
    "Irmão": ["irmão"],
    "Irmã": ["irma", "irmã"],
    "Avô": ["avô"],
    "Avó": ["avó", "avo"],
    "Bisavô": [],
    "Bisavó": ["bisavó"],
    "Neto": ["neto", "neto/filho"],
    "Neta": ["neta"],
    "Bisneto": ["bisneto"],
    "Bisneta": ["bisneta"],
    "Genro": ["genro"],
    "Nora": ["nora"],
    "Sogro": ["sogro"],
    "Sogra": ["sogra"],
    "Cunhado": ["cunhado"],
    "Cunhada": ["cunhada"],
    "Tio": ["tio"],
    "Tia": ["tia"],
    "Sobrinho": ["sobrinho"],
    "Sobrinha": ["sobrinha"],
    "Primo": ["primo"],
    "Prima": ["prima"],
    "Enteado": ["enteado"],
    "Enteada": ["enteada", "enteadaa"],
    "Padrasto": ["padrasto", "padastro", "padrastro"],
    "Madrasta": ["madastra"],
    "Cuidador": ["cuidador"],
    "Cuidadora": ["cuidadora"],
    "Responsável": ["responsavel", "responsável"],
    "Outro": [
        "",
        "-",
        "--",
        "---",
        "----",
        "-----",
        "------",
        "-------",
        "--------",
        ".",
        "......",
        "==-",
        "===",
        "====",
        "=====",
        "0---",
        "0----",
        "hfh",
        "vizinho",
        "amiga",
        "casada",
        "casado",
        "solteiro",
        "conjuge",
        "esposo da cuidora",
        "marido da sobrinha",
        "sobrinha neta",
        "ex-marido",
    ],
}

_VARIACAO_PARA_GRAU_PARENTESCO: dict[str, str] = {
    variacao: valor for valor, variacoes in _MAPA_GRAU_PARENTESCO.items() for variacao in variacoes
}


def normalizar_grau_parentesco(valor: str | None) -> str:
    """Normaliza o `grau_parentesco` (texto livre no legado) pra um dos 38
    valores fechados de `GrauParentesco`
    (app/features/composicao_familiar/models.py), usando o mesmo
    mapeamento da migração 0023. Qualquer variação não reconhecida
    (incluindo `None`/vazio) cai em `"Outro"` — mesmo fallback da
    migração, nunca levanta erro pra dado legado imprevisto.
    """
    if valor is None:
        return "Outro"
    return _VARIACAO_PARA_GRAU_PARENTESCO.get(valor.strip().lower(), "Outro")


def transformar_composicao_familiar(linha: dict) -> dict:
    return {
        "id": linha["id_composicao_familiar"],
        "id_pessoa": linha["id_pessoa"],
        "nome": linha["nome"],
        "idade": texto_ou_none(linha["idade"]),
        "grau_parentesco": normalizar_grau_parentesco(linha["grau_parentesco"]),
        "estado_civil": texto_ou_none(linha["estado_civil"]),
        "renda": texto_ou_none(linha["renda"]),
        "ocupacao": texto_ou_none(linha["ocupacao"]),
    }
