import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core import datas
from app.features.emprestimos.models import (
    Emprestimo,
    EmprestimoContrato,
    EmprestimoHistorico,
    EmprestimoItem,
    EmprestimoLinkAssinatura,
)
from app.features.emprestimos.schemas import (
    EmprestimoCreate,
    EmprestimoEntrada,
    EmprestimoItemCreate,
    EmprestimoItemUpdate,
    EmprestimoUpdate,
)
from app.features.materiais.models import Material
from app.features.materiais_locais.models import MaterialLocal
from app.features.pessoas.models import Pessoa
from app.features.pessoas.service import digitos_da_busca, somente_digitos
from app.features.usuarios.models import Usuario
from app.shared.imagem import Base64Invalido, decodificar_base64_imagem
from app.shared.pdf import DocumentoPDF


class Manter:
    """Campo que não veio no pedido, diferente de campo enviado vazio."""


MANTER = Manter()


@dataclass(frozen=True)
class Assinante:
    """Quem retira o material e assina: o responsável do empréstimo ou, sem
    ele, a própria pessoa que usa o material."""

    nome: str
    cpf: str | None
    telefone: str | None
    endereco: str | None
    email: str | None
    parentesco: str | None = None
    # Nome de quem usa o material, só quando é outra pessoa.
    beneficiario: str | None = None


def quem_assina(
    db: Session, emprestimo: Emprestimo, email: str | None | Manter = MANTER
) -> Assinante:
    pessoa = db.get(Pessoa, emprestimo.id_pessoa)
    if pessoa is None:
        raise ContratoDadosIncompletos("Pessoa do empréstimo não encontrada.")
    if isinstance(email, Manter):
        email = emprestimo.email_assinante
    if emprestimo.responsavel is not None:
        return Assinante(**emprestimo.responsavel, email=email, beneficiario=pessoa.nome)
    return Assinante(
        nome=pessoa.nome,
        cpf=pessoa.cpf,
        telefone=pessoa.telefone_principal,
        endereco=pessoa.endereco,
        email=email,
    )


def travar(db: Session, emprestimo_id: int) -> None:
    """Segura o empréstimo até o próximo commit. Quem assina e o contrato são
    conferidos e gravados um pedido por vez."""
    db.scalar(
        select(Emprestimo)
        .where(Emprestimo.id == emprestimo_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def revogar_links_ativos(db: Session, emprestimo_id: int) -> bool:
    """Não faz commit. Devolve se havia algum link para cancelar."""
    resultado = db.execute(
        update(EmprestimoLinkAssinatura)
        .where(
            EmprestimoLinkAssinatura.id_emprestimo == emprestimo_id,
            EmprestimoLinkAssinatura.usado_em.is_(None),
            EmprestimoLinkAssinatura.revogado.is_(False),
        )
        .values(revogado=True)
    )
    return resultado.rowcount > 0


def _registrar_historico(
    db: Session, id_emprestimo: int, id_usuario: int, tipo: str, observacao: str
) -> None:
    db.add(
        EmprestimoHistorico(
            id_emprestimo=id_emprestimo,
            id_usuario=id_usuario,
            tipo=tipo,
            observacao=observacao,
            # Coluna `DateTime` sem timezone (mesmo padrão de
            # `Estadia.data_entrada`) — grava naive em UTC.
            data_cadastro=datetime.now(UTC).replace(tzinfo=None),
        )
    )
    db.commit()


def _recalcular_situacao(db: Session, emprestimo: Emprestimo) -> None:
    # `Emprestimo.situacao` não é digitada pelo usuário (campo read-only no
    # legado) — recalculada a cada item criado/editado, mesma lógica de
    # `AtualizarSituacaoEmprestimo` (untFrmManutencaoEmprestimo.pas):
    # qualquer item Renovado vence; senão qualquer item Pendente vence; só
    # vira Devolvido se todos os itens estiverem Devolvido; sem itens (ou
    # nenhuma situação reconhecida), default Pendente.
    itens = list(
        db.scalars(select(EmprestimoItem).where(EmprestimoItem.id_emprestimo == emprestimo.id)).all()
    )
    situacoes = {item.situacao for item in itens}
    if "Renovado" in situacoes:
        nova_situacao = "Renovado"
    elif "Pendente" in situacoes:
        nova_situacao = "Pendente"
    elif itens and all(item.situacao == "Devolvido" for item in itens):
        nova_situacao = "Devolvido"
    else:
        nova_situacao = "Pendente"

    precisa_commit = emprestimo.situacao != nova_situacao
    emprestimo.situacao = nova_situacao

    # `data_devolucao_efetiva` mora no empréstimo (não mais no item, ver
    # models.py) — gravada automaticamente quando a situação calculada vira
    # "Devolvido", e limpa se ela for corrigida pra outra coisa depois.
    if nova_situacao == "Devolvido":
        if emprestimo.data_devolucao_efetiva is None:
            emprestimo.data_devolucao_efetiva = date.today()
            precisa_commit = True
    elif emprestimo.data_devolucao_efetiva is not None:
        emprestimo.data_devolucao_efetiva = None
        precisa_commit = True

    if precisa_commit:
        db.commit()
        db.refresh(emprestimo)


def _id_local_material(db: Session, nome: str) -> int | None:
    """Busca o id de `MaterialLocal` pelo nome — tabela pequena (cadastro
    manual, ver materiais_locais/), sem necessidade de cache."""
    return db.scalar(select(MaterialLocal.id).where(MaterialLocal.nome == nome))


def _sincronizar_situacao_material(db: Session, item: EmprestimoItem) -> None:
    """Reflete a situação do item de empréstimo na situação do material
    (ver `SituacaoMaterial`): item ativo (Pendente/Renovado) marca o
    material como "Emprestado"; devolvido libera de volta pra "Disponível"
    em "Casa". Nunca mexe em material "Inutilizado" — baixa é definitiva,
    não é desfeita por um empréstimo ou devolução. Automatiza o que antes
    era digitado manualmente pelo usuário (decisão do time, 2026-09-26)."""
    material = db.get(Material, item.id_material)
    if material is None or material.situacao == "Inutilizado":
        return
    if item.situacao == "Devolvido":
        material.situacao = "Disponível"
        id_casa = _id_local_material(db, "Casa")
        if id_casa is not None:
            material.id_local = id_casa
        material.disponivel_emprestimo = True
    else:
        material.situacao = "Emprestado"
        id_emprestimo = _id_local_material(db, "Empréstimo")
        if id_emprestimo is not None:
            material.id_local = id_emprestimo
        material.disponivel_emprestimo = False
    db.commit()


class MaterialJaNoEmprestimo(Exception):
    pass


def _verificar_material_duplicado(
    db: Session, emprestimo_id: int, id_material: int, excluir_item_id: int | None = None
) -> None:
    """Um material não pode ter dois itens ativos (não "Devolvido") no
    mesmo empréstimo — fisicamente é o mesmo objeto, não faz sentido
    emprestá-lo duas vezes na mesma ficha. Um item já "Devolvido" não
    conta (o material pode ser re-emprestado depois, no mesmo registro ou
    em outro)."""
    consulta = select(EmprestimoItem.id).where(
        EmprestimoItem.id_emprestimo == emprestimo_id,
        EmprestimoItem.id_material == id_material,
        EmprestimoItem.situacao != "Devolvido",
    )
    if excluir_item_id is not None:
        consulta = consulta.where(EmprestimoItem.id != excluir_item_id)
    if db.scalar(consulta) is not None:
        raise MaterialJaNoEmprestimo("Este material já está incluído neste empréstimo.")


def _validar_itens_duplicados_na_criacao(itens: list[EmprestimoItemCreate]) -> None:
    """Mesma regra de `_verificar_material_duplicado`, aplicada aos itens
    aninhados na criação de um empréstimo novo (ainda sem id pra consultar
    o banco)."""
    vistos: set[int] = set()
    for item in itens:
        if item.situacao == "Devolvido":
            continue
        if item.id_material in vistos:
            raise MaterialJaNoEmprestimo("Este material já está incluído neste empréstimo.")
        vistos.add(item.id_material)


def _descricao_item(db: Session, item: EmprestimoItem) -> str:
    material = db.get(Material, item.id_material)
    descricao_material = material.descricao if material else f"material #{item.id_material}"
    return f"{descricao_material} (situação: {item.situacao or '-'})"


def listar(
    db: Session,
    id_pessoa: int | None = None,
    situacao: str | None = None,
    busca: str | None = None,
    responsavel: str | None = None,
    vencimento: str | None = None,
    data_emprestimo_inicio: date | None = None,
    data_emprestimo_fim: date | None = None,
    data_devolucao_inicio: date | None = None,
    data_devolucao_fim: date | None = None,
    skip: int = 0,
    take: int = 50,
) -> tuple[list[Emprestimo], int]:
    consulta = select(Emprestimo).where(Emprestimo.ativo.is_(True))
    if id_pessoa is not None:
        consulta = consulta.where(Emprestimo.id_pessoa == id_pessoa)
    if situacao is not None:
        consulta = consulta.where(Emprestimo.situacao == situacao)
    if busca:
        # Nome da pessoa não está em Emprestimo — precisa do join só
        # quando a busca é usada, pra não pesar a listagem padrão.
        # Também acha por descrição/nº patrimônio de qualquer item do
        # empréstimo — subconsulta (IN) em vez de join, pra um empréstimo
        # com vários itens casando não aparecer duplicado.
        termo = f"%{busca}%"
        ids_por_material = (
            select(EmprestimoItem.id_emprestimo)
            .join(Material, Material.id == EmprestimoItem.id_material)
            .where(or_(Material.descricao.ilike(termo), Material.numero_patrimonio.ilike(termo)))
        )
        consulta = consulta.join(Pessoa, Pessoa.id == Emprestimo.id_pessoa).where(
            or_(
                Pessoa.nome.ilike(termo),
                Emprestimo.responsavel_nome.ilike(termo),
                Emprestimo.id.in_(ids_por_material),
            )
        )
    if responsavel:
        # Pesquisa geral: só quem assina, pelos mesmos dados que acham pessoas.
        condicoes = [Emprestimo.responsavel_nome.ilike(f"%{responsavel}%")]
        if digitos := digitos_da_busca(responsavel):
            condicoes += [
                somente_digitos(coluna).like(f"%{digitos}%")
                for coluna in (Emprestimo.responsavel_cpf, Emprestimo.responsavel_telefone)
            ]
        consulta = consulta.where(or_(*condicoes))
    if vencimento is not None:
        # Mesmo horizonte dos avisos da tela Início.
        hoje = date.today()
        consulta = consulta.where(Emprestimo.situacao != "Devolvido")
        if vencimento == "vencido":
            consulta = consulta.where(Emprestimo.data_devolucao < hoje)
        else:
            limite = hoje + timedelta(days=DIAS_HORIZONTE_ALERTA_VENCIMENTO)
            consulta = consulta.where(Emprestimo.data_devolucao.between(hoje, limite))
    if data_emprestimo_inicio is not None:
        consulta = consulta.where(Emprestimo.data_emprestimo >= data_emprestimo_inicio)
    if data_emprestimo_fim is not None:
        consulta = consulta.where(Emprestimo.data_emprestimo <= data_emprestimo_fim)
    if data_devolucao_inicio is not None:
        consulta = consulta.where(Emprestimo.data_devolucao >= data_devolucao_inicio)
    if data_devolucao_fim is not None:
        consulta = consulta.where(Emprestimo.data_devolucao <= data_devolucao_fim)

    total = db.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    itens = db.scalars(consulta.order_by(Emprestimo.id.desc()).offset(skip).limit(take)).all()
    return list(itens), total


def anexar_resumo(db: Session, emprestimos: list[Emprestimo]) -> list[Emprestimo]:
    """Anexa `itens` (atributo transiente, com material/patrimônio já
    resolvidos) e `nome_pessoa` a cada empréstimo da listagem — uma consulta
    só pra todos, sem N+1."""
    if not emprestimos:
        return emprestimos
    itens = list(
        db.scalars(
            select(EmprestimoItem)
            .where(EmprestimoItem.id_emprestimo.in_({e.id for e in emprestimos}))
            .order_by(EmprestimoItem.id)
        )
    )
    _anexar_material(db, itens)
    nomes = dict(
        db.execute(
            select(Pessoa.id, Pessoa.nome).where(Pessoa.id.in_({e.id_pessoa for e in emprestimos}))
        ).all()
    )
    por_emprestimo: dict[int, list[EmprestimoItem]] = {}
    for item in itens:
        por_emprestimo.setdefault(item.id_emprestimo, []).append(item)
    for emprestimo in emprestimos:
        emprestimo.itens = por_emprestimo.get(emprestimo.id, [])  # type: ignore[attr-defined]
        emprestimo.nome_pessoa = nomes.get(  # type: ignore[attr-defined]
            emprestimo.id_pessoa, f"Pessoa #{emprestimo.id_pessoa}"
        )
    return emprestimos


def buscar(db: Session, emprestimo_id: int) -> Emprestimo | None:
    return db.get(Emprestimo, emprestimo_id)


DIAS_HORIZONTE_ALERTA_VENCIMENTO = 14


def listar_alertas_vencimento(
    db: Session, dias_horizonte: int = DIAS_HORIZONTE_ALERTA_VENCIMENTO
) -> list[dict]:
    """Itens ainda não devolvidos cujo empréstimo tem `data_devolucao`
    dentro do horizonte (padrão 14 dias) ou já vencida — painel da tela
    Início (ver `schemas.AlertaVencimentoEmprestimo`). `data_devolucao`
    mora no empréstimo (nível compartilhado por todos os itens, ver
    models.py), não mais no item. Ordenado do mais urgente (vencido há mais
    tempo) pro menos urgente."""
    hoje = date.today()
    limite = hoje + timedelta(days=dias_horizonte)
    consulta = (
        select(EmprestimoItem, Emprestimo, Pessoa, Material)
        .join(Emprestimo, EmprestimoItem.id_emprestimo == Emprestimo.id)
        .join(Pessoa, Emprestimo.id_pessoa == Pessoa.id)
        .join(Material, EmprestimoItem.id_material == Material.id)
        .where(
            Emprestimo.ativo.is_(True),
            EmprestimoItem.situacao != "Devolvido",
            Emprestimo.data_devolucao.is_not(None),
            Emprestimo.data_devolucao <= limite,
        )
        .order_by(Emprestimo.data_devolucao)
    )
    return [
        {
            "id_emprestimo": emprestimo.id,
            "id_item": item.id,
            "id_pessoa": pessoa.id,
            "nome_pessoa": pessoa.nome,
            "telefone_pessoa": pessoa.telefone_principal,
            "responsavel_nome": emprestimo.responsavel_nome,
            "responsavel_telefone": emprestimo.responsavel_telefone,
            "descricao_material": material.descricao,
            "numero_patrimonio_material": material.numero_patrimonio,
            "data_devolucao": emprestimo.data_devolucao,
            "dias_restantes": (emprestimo.data_devolucao - hoje).days,
        }
        for item, emprestimo, pessoa, material in db.execute(consulta).all()
    ]


def _conferir_datas(dados: EmprestimoEntrada, atual: Emprestimo | None = None) -> None:
    inicio, previsao = dados.data_emprestimo, dados.data_devolucao
    inicio_atual = atual and atual.data_emprestimo
    previsao_atual = atual and atual.data_devolucao
    datas.conferir_passada("empréstimo", inicio, inicio_atual, previsao_atual)
    if previsao and datas.mudou(previsao, previsao_atual):
        de = inicio or datas.um_ano_antes(previsao_atual)
        datas.entre("devolução prevista", previsao, de, datas.um_ano_depois())
    elif previsao and inicio and datas.mudou(inicio, inicio_atual) and previsao < inicio:
        raise datas.DataForaDoLimite("A devolução prevista não pode ser antes do empréstimo")


def criar(db: Session, dados: EmprestimoCreate, id_usuario: int) -> Emprestimo:
    _validar_itens_duplicados_na_criacao(dados.itens)
    _conferir_datas(dados)

    # Situação inicial do cabeçalho é sempre "Pendente" (mesmo default do
    # legado ao criar um novo registro, `btnNovoClick`) — recalculada logo
    # abaixo a partir dos itens aninhados, se houver algum.
    campos_emprestimo = dados.model_dump(exclude={"itens"})
    emprestimo = Emprestimo(**campos_emprestimo, situacao="Pendente")
    db.add(emprestimo)
    db.flush()  # gera emprestimo.id sem fechar a transação, pra usar como FK abaixo

    itens_criados = []
    for item_dados in dados.itens:
        item = EmprestimoItem(
            id_emprestimo=emprestimo.id, **item_dados.model_dump(exclude={"id_usuario"})
        )
        db.add(item)
        itens_criados.append(item)

    db.commit()
    db.refresh(emprestimo)
    _recalcular_situacao(db, emprestimo)
    _registrar_historico(db, emprestimo.id, id_usuario, "Inclusão", "Cadastro do registro.")

    for item in itens_criados:
        db.refresh(item)
        _sincronizar_situacao_material(db, item)
        _registrar_historico(
            db,
            emprestimo.id,
            id_usuario,
            "Item incluído",
            f"Item incluído: {_descricao_item(db, item)}",
        )

    return emprestimo


class ResponsavelJaAssinou(Exception):
    pass


def _identidade_assinante(emprestimo: Emprestimo) -> tuple:
    return (emprestimo.id_pessoa, emprestimo.responsavel_nome, emprestimo.responsavel_cpf)


def atualizar(
    db: Session, emprestimo: Emprestimo, dados: EmprestimoUpdate, id_usuario: int
) -> Emprestimo:
    travar(db, emprestimo.id)
    _conferir_datas(dados, emprestimo)
    observacao_anterior = emprestimo.observacao or ""
    assinante_anterior = _identidade_assinante(emprestimo)

    campos = dados.model_dump()
    # Uma tela aberta antes desta versão não manda estes campos: não apaga.
    for campo in {"responsavel", "email_assinante"} - dados.model_fields_set:
        del campos[campo]

    for campo, valor in campos.items():
        setattr(emprestimo, campo, valor)

    assinante_atual = _identidade_assinante(emprestimo)
    if (
        assinante_atual[1:] != assinante_anterior[1:]
        and _buscar_contrato_original(db, emprestimo.id) is not None
    ):
        # O termo de renovação é um aditivo: tem de ser da mesma parte.
        db.rollback()
        raise ResponsavelJaAssinou(
            "O contrato já foi assinado, então o nome e o CPF de quem assina não mudam mais. "
            "Para trocar o responsável, finalize este empréstimo e faça outro."
        )
    # O link foi entregue a quem ia assinar antes: não pode valer para outro CPF.
    link_cancelado = assinante_atual != assinante_anterior and revogar_links_ativos(
        db, emprestimo.id
    )
    db.commit()
    db.refresh(emprestimo)

    if assinante_atual[1:] != assinante_anterior[1:]:
        texto = (
            f"Responsável pela retirada e assinatura: {emprestimo.responsavel_nome}."
            if emprestimo.responsavel_nome
            else "Sem responsável: quem usa o material é quem assina."
        )
        _registrar_historico(db, emprestimo.id, id_usuario, "Alteração", texto)
    if link_cancelado:
        _registrar_historico(
            db,
            emprestimo.id,
            id_usuario,
            "Link de assinatura",
            "Link de assinatura cancelado porque quem assina mudou.",
        )

    observacao_nova = emprestimo.observacao or ""
    if observacao_nova != observacao_anterior:
        # Observação normalmente cresce por acréscimo (usuário vai
        # completando o texto anterior) — nesse caso o histórico guarda só
        # o trecho novo, em vez de repetir tudo de novo a cada alteração.
        # Ver `qryDadosBeforePost` em `untDtmManutencaoEmprestimo.pas`.
        if observacao_nova.startswith(observacao_anterior):
            texto = observacao_nova[len(observacao_anterior):].strip()
        else:
            texto = f'Observação alterada de "{observacao_anterior}" para "{observacao_nova}"'

        if texto:
            _registrar_historico(db, emprestimo.id, id_usuario, "Alteração", texto)

    return emprestimo


def inativar(db: Session, emprestimo: Emprestimo) -> None:
    emprestimo.ativo = False
    db.commit()


def _anexar_material(db: Session, itens: list[EmprestimoItem]) -> list[EmprestimoItem]:
    """Anexa `descricao_material`/`tem_foto_material`/`numero_patrimonio_material`
    (atributos transientes, não persistidos em `emprestimo_item`) a cada
    item, pra popular `EmprestimoItemResponse` sem N+1 — usado pelo front
    pra mostrar a descrição, a miniatura e o número do patrimônio do
    material na listagem de itens do empréstimo."""
    if not itens:
        return itens
    materiais = {
        m.id: m
        for m in db.scalars(
            select(Material).where(Material.id.in_({item.id_material for item in itens}))
        )
    }
    for item in itens:
        material = materiais.get(item.id_material)
        item.descricao_material = (  # type: ignore[attr-defined]
            material.descricao if material else f"material #{item.id_material}"
        )
        item.tem_foto_material = material.tem_foto if material else False  # type: ignore[attr-defined]
        item.numero_patrimonio_material = (  # type: ignore[attr-defined]
            material.numero_patrimonio if material else None
        )
    return itens


def listar_itens(db: Session, emprestimo_id: int) -> list[EmprestimoItem]:
    consulta = select(EmprestimoItem).where(EmprestimoItem.id_emprestimo == emprestimo_id)
    itens = list(db.scalars(consulta.order_by(EmprestimoItem.id)).all())
    return _anexar_material(db, itens)


def adicionar_item(
    db: Session, emprestimo_id: int, dados: EmprestimoItemCreate, id_usuario: int
) -> EmprestimoItem:
    if dados.situacao != "Devolvido":
        _verificar_material_duplicado(db, emprestimo_id, dados.id_material)

    item = EmprestimoItem(
        id_emprestimo=emprestimo_id, **dados.model_dump(exclude={"id_usuario"})
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    emprestimo = db.get(Emprestimo, emprestimo_id)
    if emprestimo is not None:
        _recalcular_situacao(db, emprestimo)
    _sincronizar_situacao_material(db, item)
    _registrar_historico(
        db, emprestimo_id, id_usuario, "Item incluído", f"Item incluído: {_descricao_item(db, item)}"
    )
    _anexar_material(db, [item])
    return item


def buscar_item(db: Session, item_id: int) -> EmprestimoItem | None:
    return db.get(EmprestimoItem, item_id)


def atualizar_item(
    db: Session, item: EmprestimoItem, dados: EmprestimoItemUpdate, id_usuario: int
) -> EmprestimoItem:
    if dados.situacao != "Devolvido":
        _verificar_material_duplicado(
            db, item.id_emprestimo, dados.id_material, excluir_item_id=item.id
        )

    for campo, valor in dados.model_dump(exclude={"id_usuario"}).items():
        setattr(item, campo, valor)
    db.commit()
    db.refresh(item)
    emprestimo = db.get(Emprestimo, item.id_emprestimo)
    if emprestimo is not None:
        _recalcular_situacao(db, emprestimo)
    _sincronizar_situacao_material(db, item)
    _registrar_historico(
        db, item.id_emprestimo, id_usuario, "Item alterado", f"Item alterado: {_descricao_item(db, item)}"
    )
    _anexar_material(db, [item])
    return item


def devolver(
    db: Session, emprestimo: Emprestimo, id_usuario: int, data_devolucao: date | None = None
) -> Emprestimo:
    # Devolução em massa: marca o empréstimo e todos os itens ainda não
    # devolvidos como "Devolvido", e libera cada material associado (ver
    # `_sincronizar_situacao_material`) — mesma regra do legado
    # (`AtualizarSituacaoMaterial` em untDtmManutencaoEmprestimo.pas), que
    # só não libera material já baixado ("Inutilizado", baixa definitiva).
    if data_devolucao:
        hoje = datas.hoje()
        de = min(emprestimo.data_emprestimo or datas.um_ano_antes(), hoje)
        datas.entre("devolução", data_devolucao, de, hoje)
    data_efetiva = data_devolucao or date.today()
    itens = list(
        db.scalars(select(EmprestimoItem).where(EmprestimoItem.id_emprestimo == emprestimo.id)).all()
    )

    itens_devolvidos = [item for item in itens if item.situacao != "Devolvido"]
    for item in itens_devolvidos:
        item.situacao = "Devolvido"
        _sincronizar_situacao_material(db, item)

    db.commit()
    db.refresh(emprestimo)
    _recalcular_situacao(db, emprestimo)

    # `_recalcular_situacao` grava a data efetiva como hoje quando o
    # empréstimo vira "Devolvido" — sobrescreve aqui se o cliente mandou uma
    # data explícita diferente (ex.: devolução registrada em atraso). Só
    # quando *esta* chamada devolveu algum item de verdade — chamar
    # `/devolver` num empréstimo já totalmente devolvido é idempotente, não
    # deve alterar a data efetiva já gravada antes.
    if itens_devolvidos and emprestimo.situacao == "Devolvido" and emprestimo.data_devolucao_efetiva != data_efetiva:
        emprestimo.data_devolucao_efetiva = data_efetiva
        db.commit()
        db.refresh(emprestimo)

    for item in itens_devolvidos:
        db.refresh(item)
        _registrar_historico(
            db, emprestimo.id, id_usuario, "Item alterado", f"Item alterado: {_descricao_item(db, item)}"
        )

    return emprestimo


class RenovacaoInvalida(Exception):
    pass


def renovar(
    db: Session,
    emprestimo: Emprestimo,
    id_usuario: int,
    dias: int,
    ids_itens_devolver: list[int] | None = None,
) -> Emprestimo:
    # Ação rápida pedida pelo time (2026-09-28, painel de vencimentos da
    # tela Início): soma `dias` à data prevista de devolução (a partir de
    # hoje, se o empréstimo ainda não tinha prazo) e marca os itens ainda
    # não devolvidos como "Renovado" — mesma prioridade de
    # `_recalcular_situacao` (Renovado vence sobre Pendente), então o
    # cabeçalho reflete a renovação. Itens já "Devolvido" não são tocados
    # (renovar não reabre um item que já voltou).
    #
    # 2026-09-30: `ids_itens_devolver` permite devolver parte dos itens na
    # mesma renovação (o histórico real mostra renovações em que um item
    # voltou e outro foi renovado) — esses vão pra "Devolvido" (libera o
    # material, ver `_sincronizar_situacao_material`) e só o restante é
    # renovado. `EmprestimoItem.renovacao` (texto livre no legado) recebe o
    # mesmo formato observado nos dados reais.
    itens = list(
        db.scalars(select(EmprestimoItem).where(EmprestimoItem.id_emprestimo == emprestimo.id)).all()
    )
    itens_por_id = {item.id: item for item in itens}
    ids_devolver = set(ids_itens_devolver or [])

    for item_id in ids_devolver:
        item = itens_por_id.get(item_id)
        if item is None:
            raise RenovacaoInvalida(f"Item {item_id} não pertence a este empréstimo.")
        if item.situacao == "Devolvido":
            raise RenovacaoInvalida(f"Item {item_id} já foi devolvido.")

    itens_a_renovar = [i for i in itens if i.situacao != "Devolvido" and i.id not in ids_devolver]
    if ids_devolver and not itens_a_renovar:
        raise RenovacaoInvalida(
            "Nenhum item para renovar — para devolver todos os itens, use a finalização do empréstimo."
        )

    hoje = date.today()
    base = emprestimo.data_devolucao or hoje
    limite = datas.um_ano_depois()
    if dias > (limite - base).days:
        raise datas.DataForaDoLimite(
            f"A nova devolução pode ser até {limite:%d/%m/%Y}. Renove por menos dias"
        )
    nova_data_devolucao = base + timedelta(days=dias)
    emprestimo.data_devolucao = nova_data_devolucao

    itens_devolvidos = [itens_por_id[i] for i in ids_devolver]
    for item in itens_devolvidos:
        item.situacao = "Devolvido"
        item.renovacao = f"Devolvido em {hoje.strftime('%d/%m/%Y')}"
    for item in itens_a_renovar:
        item.situacao = "Renovado"
        item.renovacao = f"Renovado para dia {nova_data_devolucao.strftime('%d/%m/%Y')}"

    db.commit()
    for item in itens_devolvidos:
        _sincronizar_situacao_material(db, item)
    db.refresh(emprestimo)
    _recalcular_situacao(db, emprestimo)

    descricao = (
        f"Prazo renovado por {dias} dia(s) — nova devolução prevista: "
        f"{nova_data_devolucao.strftime('%d/%m/%Y')}."
    )
    if itens_devolvidos:
        devolvidos = ", ".join(_descricao_item(db, i) for i in itens_devolvidos)
        descricao += f" Devolvido(s) na renovação: {devolvidos}."
    _registrar_historico(db, emprestimo.id, id_usuario, "Renovação", descricao)

    return emprestimo


def listar_historico(db: Session, emprestimo_id: int) -> list[EmprestimoHistorico]:
    consulta = select(EmprestimoHistorico).where(EmprestimoHistorico.id_emprestimo == emprestimo_id)
    return list(db.scalars(consulta.order_by(EmprestimoHistorico.data_cadastro.desc())).all())


class ContratoJaAssinado(Exception):
    pass


class ContratoDadosIncompletos(Exception):
    pass


class RenovacaoSemContratoOriginal(Exception):
    pass


TAMANHO_MAXIMO_ASSINATURA_BYTES = 2 * 1024 * 1024

# Texto do modelo real cedido pela CAAF (2026-09-16, "Contrato de Comodato
# de Bem Móvel - Empréstimo Solidário") — substitui o rascunho genérico
# anterior (ver git history / emprestimo.legacy.md). Cláusulas fixas
# (endereço/CNPJ da entidade, tabela de taxas, foro etc.) reproduzidas
# literalmente do modelo; só os campos abaixo são preenchidos por
# empréstimo: beneficiário, responsável (CPF/endereço/telefone), item(ns)
# emprestado(s) e prazo de vigência.
_RODAPE_CONTRATO = [
    "Abrigo: R. Dom Pedro II, 140, Cidade Nova - Porto União/SC. Tel.: (42) 3522-7765",
    "Bazar: R. Frei Rogério, 142, Centro - Porto União/SC. Tel.: (42) 3522-0322",
    "e-mail: contato@casaamorfraterno.org",
]

_TEXTO_INSTITUCIONAL = (
    "A Associação Família Zalewski - Casa de Apoio Amor Fraterno (CAAF) é uma instituição "
    "beneficente, sem fins lucrativos, mantida por doações e trabalho voluntário, que tem "
    "como finalidade oferecer acolhimento, hospedagem, alimentação e assistência a pacientes "
    "em tratamento de saúde e seus acompanhantes. Como forma de ampliar esse atendimento, a "
    "instituição mantém o Projeto Empréstimo Solidário, que disponibiliza gratuitamente "
    "equipamentos de apoio e recuperação, como cadeiras de rodas, andadores, muletas, camas "
    "hospitalares, bengalas e outros dispositivos auxiliares, contribuindo para a recuperação, "
    "mobilidade e qualidade de vida dos beneficiários que não possuem condições de adquiri-los."
)

_TEXTO_PARTES = (
    "Por este instrumento particular, de um lado Associação Família Zalewski - Casa de Apoio "
    "Amor Fraterno, com sede na cidade de Porto União, Estado de Santa Catarina, à Rua Dom "
    "Pedro II, nº 140, Cidade Nova, inscrita no CNPJ sob o nº 10.201.460/0001-31, neste ato "
    "representada por sua Presidente Laurete Dub Pinto Conte, doravante denominada simplesmente "
    "COMODANTE, e, de outro, **Responsável: {nome}{parentesco} CPF: {cpf} Endereço {endereco} "
    "Telefone {telefone}{email}** Doravante denominado simplesmente de COMODATÁRIO, tem entre si como justo e "
    "acordado o que segue que se obrigam a cumprir por si e seus sucessores."
)

_CLAUSULA_1 = (
    "1. A Casa de Apoio Amor Fraterno (CAAF), na qualidade de legítima proprietária **de "
    "{itens}**, empresta ao comodatário gratuitamente, a título de comodato, em perfeito "
    "funcionamento, por meio do Projeto Empréstimo Solidário{beneficiario}."
)

_CLAUSULA_2 = (
    "2. O PRAZO DE VIGÊNCIA deste contrato será de **{dias} DIAS**, com início em **{inicio}** "
    "e término em **{termino}**, data em que o __Responsável pelo Empréstimo__ deverá devolver o "
    "bem acima especificado nas mesmas condições em que recebeu, ou entrar em contato, "
    "solicitando a prorrogação do prazo. **O prazo máximo de empréstimo é de 6 (seis) meses.**"
)

_CLAUSULA_3 = (
    "**3. Só poderá ser realizada a renovação do Empréstimo se este estiver dentro do prazo de "
    "vigência, ou seja, caso o contrato esteja vencido, não será realizada a renovação do "
    "equipamento.**"
)

_CLAUSULA_4 = (
    "4. O **RESPONSÁVEL** pelo Empréstimo compromete-se a **ZELAR PELA CONSERVAÇÃO DO "
    "EQUIPAMENTO** recebido em comodato, utilizando-o de forma adequada e exclusivamente para "
    "sua finalidade. O equipamento será entregue após vistoria realizada pela CAAF, sendo "
    "registrado seu estado de conservação no momento do empréstimo. A devolução do equipamento "
    "ficará sujeita à nova vistoria da CAAF, que verificará suas condições de conservação e "
    "funcionamento na entrega do item, levando em consideração o desgaste de uso normal."
)

_TEXTO_DANOS = (
    "Por se tratar de equipamentos adquiridos e mantidos por meio de doações, o beneficiário "
    "compromete-se a utilizá-los com zelo e responsabilidade, preservando seu estado de "
    "conservação para que a instituição possa continuar atendendo outros usuários. O empréstimo "
    "é realizado GRATUITAMENTE, exceto se houver avarias. Caso o equipamento apresente danos "
    "decorrentes de mau uso, negligência, imprudência ou falta de conservação, o Responsável "
    "pelo Empréstimo deverá, a seu critério: I - providenciar o conserto do equipamento por "
    "profissional capacitado, devolvendo-o em perfeitas condições de uso e funcionamento, "
    "mediante aprovação da Casa de Apoio Amor Fraterno; ou II - efetuar o pagamento do valor "
    "correspondente ao reparo ou reposição do equipamento, conforme apresentado pela CAAF."
)

_CLAUSULA_5_INTRO = "5. Seguem os **valores de taxa de cada item**, caso haja constatação de avaria do equipamento:"

_TABELA_TAXAS = [
    ("Bota Ortopédica/Imobilizador/Colar/Colete/faixa", "R$ 40,00"),
    ("Colchão Pneumático", "R$ 50,00"),
    ("Muletas/Bengalas", "R$ 50,00"),
    ("Andador", "R$ 50,00"),
    ("Cadeira de Rodas", "R$ 150,00"),
    ("Cadeira de Banho", "R$ 130,00"),
    ("Cama Hospitalar", "R$ 400,00"),
    ("Concentrador de Oxigênio", "R$ 1000,00"),
    ("Cilindro c/ suporte", "R$ 500,00"),
]

_TEXTO_COLCHAO = (
    "(No processo de devolução, o colchão pneumático deverá permanecer conectado à tomada por "
    "24 horas para verificação de possíveis furos, vazamentos ou outros danos. Somente após "
    "essa inspeção e confirmação de que o equipamento está em condições adequadas será "
    "realizada a baixa no sistema.)"
)

_CLAUSULA_6 = (
    "6. Para os itens Concentrador de Oxigênio e Cilindro c/ suporte, a depender do dano no "
    "equipamento, poderá haver pena de realizar o pagamento do valor total atualizado do bem."
)
_CLAUSULA_7 = "7. O cilindro de oxigênio deve ser devolvido recarregado diretamente na CAAF."
_CLAUSULA_8 = (
    "8. O **Responsável pelo Empréstimo** deverá **DEVOLVER** o bem devidamente "
    "**HIGIENIZADO**, caso contrário deverá **PAGAR A TAXA** de R$ 40,00 para higienização do "
    "equipamento."
)
_CLAUSULA_9 = (
    "9. É vedado ao **Responsável pelo Empréstimo** sub-comodatar ou locar o equipamento "
    "emprestado a terceiros, bem como ceder ou transferir o presente contrato sem prévia "
    "autorização, por escrito, da Casa de Apoio Amor Fraterno."
)
_CLAUSULA_10 = (
    "10. As despesas com o **TRANSPORTE** do bem da sede da Casa de Apoio até a residência do "
    "beneficiário serão de inteira responsabilidade do **Responsável pelo Empréstimo**, tanto "
    "na retirada quanto na devolução."
)
_CLAUSULA_11 = (
    "11. Caso a CAAF necessite realizar a busca de qualquer equipamento emprestado, será "
    "cobrada taxa de transporte no valor de R$ 150,00, independentemente do tipo de "
    "equipamento. O valor destina-se a cobrir custos de combustível, veículo, motorista e "
    "demais despesas relacionadas ao deslocamento."
)
_CLAUSULA_12 = (
    "12. O presente instrumento será considerado rescindido de pleno direito em caso de "
    "infração, por parte do **Responsável pelo Empréstimo**, de qualquer cláusula acordada, "
    "assegurado à Casa de Apoio Amor Fraterno o direito de retirar, de onde quer que esteja, o "
    "bem ora cedido em comodato."
)
_CLAUSULA_13 = (
    "13. As partes elegem o foro da Comarca de Porto União, com exclusão de qualquer outro, por "
    "mais privilegiado que seja, para dirimir eventuais dúvidas ou litígios decorrentes deste "
    "contrato."
)

_TEXTO_ENCERRAMENTO = "E assim, por estarem justas e contratadas, as partes assinam o presente em duas vias de igual teor."
_TEXTO_DECLARACAO = (
    "**Declaro que recebi o equipamento descrito neste contrato em perfeitas condições de uso, "
    "funcionamento e conservação, comprometendo-me a devolvê-lo nas mesmas condições.**"
)

_MESES_PT = {
    1: "janeiro", 2: "fevereiro", 3: "março", 4: "abril", 5: "maio", 6: "junho",
    7: "julho", 8: "agosto", 9: "setembro", 10: "outubro", 11: "novembro", 12: "dezembro",
}


def _md(texto: str | None) -> str:
    """Texto digitado dentro de parágrafo com markdown: `ana__silva` não pode
    virar sublinhado nem perder caracteres."""
    return re.sub(r"(\*\*|__|--|~~)", r"\\\1", texto) if texto else "-"


def _data_por_extenso(data: date) -> str:
    return f"{data.day} de {_MESES_PT[data.month]} de {data.year}"


def _texto_itens_contrato(db: Session, itens: list[EmprestimoItem]) -> str:
    descricoes = []
    for item in itens:
        material = db.get(Material, item.id_material)
        nome = material.descricao.upper() if material else f"MATERIAL #{item.id_material}"
        numero_patrimonio = material.numero_patrimonio if material else None
        descricoes.append(
            f"01 (UM) {nome} Nº {numero_patrimonio}" if numero_patrimonio else f"01 (UM) {nome}"
        )
    if not descricoes:
        return "bem(ns) a ser(em) especificado(s)"
    return " e ".join(descricoes)


def _prazo_vigencia_contrato(emprestimo: Emprestimo) -> tuple[date, date, int]:
    # Prazo é do empréstimo, não do item (ver models.py) — um único
    # início/término vale pro contrato inteiro, mesmo com vários itens.
    inicio = emprestimo.data_emprestimo or date.today()
    termino = emprestimo.data_devolucao or inicio
    return inicio, termino, (termino - inicio).days


def _gerar_pdf_contrato(
    db: Session,
    emprestimo: Emprestimo,
    assinante: Assinante,
    itens: list[EmprestimoItem],
    assinatura_png: bytes | None,
) -> bytes:
    identificador = emprestimo.numero_contrato or f"#{emprestimo.id}"
    inicio, termino, dias = _prazo_vigencia_contrato(emprestimo)

    pdf = DocumentoPDF(rodape=_RODAPE_CONTRATO)
    pdf.titulo_documento(f"CONTRATO DE COMODATO DE BEM MÓVEL EMPRÉSTIMO SOLIDÁRIO\n{identificador}")

    pdf.paragrafo(f"IDENTIFICAÇÃO DO(A) BENEFICIÁRIO: **{_md(assinante.beneficiario or assinante.nome)}**.")
    pdf.paragrafo(_TEXTO_INSTITUCIONAL)
    parentesco = (
        f" (vínculo com o(a) beneficiário(a): {_md(assinante.parentesco)})"
        if assinante.parentesco
        else ""
    )
    pdf.paragrafo(
        _TEXTO_PARTES.format(
            nome=_md(assinante.nome),
            parentesco=parentesco,
            cpf=_md(assinante.cpf),
            endereco=_md(assinante.endereco),
            telefone=_md(assinante.telefone),
            email=f" E-mail {_md(assinante.email)}" if assinante.email else "",
        )
    )

    pdf.paragrafo(
        _CLAUSULA_1.format(
            itens=_texto_itens_contrato(db, itens),
            beneficiario=(
                f", para uso do(a) beneficiário(a) **{_md(assinante.beneficiario)}**"
                if assinante.beneficiario
                else ""
            ),
        )
    )
    pdf.paragrafo(
        _CLAUSULA_2.format(
            dias=dias, inicio=inicio.strftime("%d/%m/%Y"), termino=termino.strftime("%d/%m/%Y")
        )
    )
    pdf.paragrafo(_CLAUSULA_3)
    pdf.paragrafo(_CLAUSULA_4)
    pdf.paragrafo(_TEXTO_DANOS)
    pdf.paragrafo(_CLAUSULA_5_INTRO)
    pdf.tabela(["ITEM/EQUIPAMENTO", "VALOR"], [list(linha) for linha in _TABELA_TAXAS])
    pdf.paragrafo(_TEXTO_COLCHAO)
    pdf.paragrafo(_CLAUSULA_6)
    pdf.paragrafo(_CLAUSULA_7)
    pdf.paragrafo(_CLAUSULA_8)
    pdf.paragrafo(_CLAUSULA_9)
    pdf.paragrafo(_CLAUSULA_10)
    pdf.paragrafo(_CLAUSULA_11)
    pdf.paragrafo(_CLAUSULA_12)
    pdf.paragrafo(_CLAUSULA_13)
    pdf.paragrafo(_TEXTO_ENCERRAMENTO)
    pdf.paragrafo(_TEXTO_DECLARACAO)
    pdf.paragrafo(f"Porto União, {_data_por_extenso(date.today())}.")

    pdf.campo_assinatura(f"{assinante.nome} - Responsável pelo Empréstimo", imagem_assinatura=assinatura_png)
    pdf.assinaturas_lado_a_lado(
        [("Laurete Dub Pinto Conte", "Presidente"), ("Cinthia Keiser", "Gerente Geral")]
    )

    return pdf.gerar_bytes()


# Termo aditivo, sem modelo cedido pela CAAF (decisão de produto,
# 2026-09-26 — time pediu "um contrato pra quando precisa renovar o
# prazo", sem especificar o texto). Bem mais curto que o comodato original:
# não repete cláusulas fixas (tabela de taxas, danos, foro etc., que
# continuam valendo do contrato original) — só identifica o beneficiário,
# reafirma o(s) item(ns) já emprestado(s) e formaliza o novo prazo.
_TITULO_TERMO_RENOVACAO = "TERMO ADITIVO DE RENOVAÇÃO DE PRAZO — EMPRÉSTIMO SOLIDÁRIO"

_TEXTO_RENOVACAO_INTRO = (
    "O presente termo é aditivo ao Contrato de Comodato de Bem Móvel — Empréstimo Solidário "
    "firmado em **{data_original}** entre a Associação Família Zalewski - Casa de Apoio Amor "
    "Fraterno (CAAF) e **{nome}**, CPF **{cpf}**{beneficiario}, referente a **{itens}**, e tem por única "
    "finalidade prorrogar o prazo de devolução do(s) bem(ns) acima. Permanecem em pleno vigor, "
    "sem alteração, todas as demais cláusulas do contrato original."
)

_TEXTO_RENOVACAO_PRAZO = (
    "**NOVO PRAZO:** o(s) bem(ns) deverá(ão) ser devolvido(s) até **{termino}**, prorrogado a "
    "partir de **{inicio}**, totalizando **{dias} dias**. **O prazo máximo de empréstimo, "
    "somadas todas as renovações, é de 6 (seis) meses.**"
)


def _gerar_pdf_termo_renovacao(
    db: Session,
    emprestimo: Emprestimo,
    assinante: Assinante,
    itens: list[EmprestimoItem],
    contrato_original: EmprestimoContrato,
    assinatura_png: bytes,
) -> bytes:
    identificador = emprestimo.numero_contrato or f"#{emprestimo.id}"
    inicio, termino, dias = _prazo_vigencia_contrato(emprestimo)

    pdf = DocumentoPDF(rodape=_RODAPE_CONTRATO)
    pdf.titulo_documento(f"{_TITULO_TERMO_RENOVACAO}\n{identificador}")

    pdf.paragrafo(f"IDENTIFICAÇÃO DO(A) BENEFICIÁRIO: **{_md(assinante.beneficiario or assinante.nome)}**.")
    pdf.paragrafo(
        _TEXTO_RENOVACAO_INTRO.format(
            data_original=contrato_original.data_assinatura.strftime("%d/%m/%Y"),
            nome=_md(assinante.nome),
            cpf=_md(assinante.cpf),
            beneficiario=(
                ", responsável pelo empréstimo para uso do(a) beneficiário(a) "
                f"**{_md(assinante.beneficiario)}**"
                if assinante.beneficiario
                else ""
            ),
            itens=_texto_itens_contrato(db, itens),
        )
    )
    pdf.paragrafo(
        _TEXTO_RENOVACAO_PRAZO.format(
            inicio=inicio.strftime("%d/%m/%Y"), termino=termino.strftime("%d/%m/%Y"), dias=dias
        )
    )
    pdf.paragrafo(_CLAUSULA_3)
    pdf.paragrafo(_TEXTO_ENCERRAMENTO)
    pdf.paragrafo(f"Porto União, {_data_por_extenso(date.today())}.")

    pdf.campo_assinatura(f"{assinante.nome} - Responsável pelo Empréstimo", imagem_assinatura=assinatura_png)
    pdf.assinaturas_lado_a_lado(
        [("Laurete Dub Pinto Conte", "Presidente"), ("Cinthia Keiser", "Gerente Geral")]
    )

    return pdf.gerar_bytes()


def listar_contratos(db: Session, emprestimo_id: int) -> list[EmprestimoContrato]:
    consulta = select(EmprestimoContrato).where(EmprestimoContrato.id_emprestimo == emprestimo_id)
    return list(db.scalars(consulta.order_by(EmprestimoContrato.data_assinatura)).all())


def buscar_contrato(db: Session, contrato_id: int) -> EmprestimoContrato | None:
    return db.get(EmprestimoContrato, contrato_id)


def _buscar_contrato_original(db: Session, emprestimo_id: int) -> EmprestimoContrato | None:
    return db.scalar(
        select(EmprestimoContrato).where(
            EmprestimoContrato.id_emprestimo == emprestimo_id,
            EmprestimoContrato.tipo == "Comodato",
        )
    )


def criar_contrato(
    db: Session,
    emprestimo: Emprestimo,
    id_usuario: int,
    assinatura_png_base64: str,
    tipo: str = "Comodato",
    email: str | None | Manter = MANTER,
) -> EmprestimoContrato:
    travar(db, emprestimo.id)
    contrato_original = _buscar_contrato_original(db, emprestimo.id)
    if tipo == "Comodato" and contrato_original is not None:
        raise ContratoJaAssinado("Este empréstimo já tem um contrato de comodato assinado.")
    if tipo == "Renovação" and contrato_original is None:
        raise RenovacaoSemContratoOriginal(
            "Este empréstimo ainda não tem um contrato de comodato assinado — "
            "assine o contrato original antes de gerar um termo de renovação."
        )

    assinatura_png = decodificar_base64_imagem(assinatura_png_base64)
    if len(assinatura_png) > TAMANHO_MAXIMO_ASSINATURA_BYTES:
        raise Base64Invalido("Assinatura maior que o limite permitido (2MB).")

    if not isinstance(email, Manter):
        emprestimo.email_assinante = email
    assinante = quem_assina(db, emprestimo)
    if db.get(Usuario, id_usuario) is None:
        raise ContratoDadosIncompletos("Usuário do empréstimo não encontrado.")

    itens = list(
        db.scalars(select(EmprestimoItem).where(EmprestimoItem.id_emprestimo == emprestimo.id)).all()
    )
    if tipo == "Renovação":
        # O termo aditivo só cobre o que foi renovado — itens devolvidos na
        # mesma renovação (ver `renovar`) não entram no texto.
        itens_renovados = [i for i in itens if i.situacao == "Renovado"] or itens
        pdf_bytes = _gerar_pdf_termo_renovacao(
            db, emprestimo, assinante, itens_renovados, contrato_original, assinatura_png
        )
    else:
        pdf_bytes = _gerar_pdf_contrato(db, emprestimo, assinante, itens, assinatura_png)

    contrato = EmprestimoContrato(
        id_emprestimo=emprestimo.id,
        id_usuario=id_usuario,
        tipo=tipo,
        assinatura=assinatura_png,
        pdf=pdf_bytes,
        data_assinatura=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(contrato)
    db.commit()
    db.refresh(contrato)

    descricao_historico = (
        "Termo de renovação de prazo assinado." if tipo == "Renovação" else "Termo de responsabilidade assinado."
    )
    _registrar_historico(
        db,
        emprestimo.id,
        id_usuario,
        "Contrato assinado" if tipo == "Comodato" else "Renovação assinada",
        descricao_historico,
    )

    return contrato
