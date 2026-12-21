import io

from PIL import Image
from sqlalchemy import distinct, func, or_, select
from sqlalchemy.orm import Session

from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.materiais.models import Material
from app.features.materiais.schemas import (
    MaterialCreate,
    MaterialUpdate,
    OrdemMateriais,
    SituacaoMaterial,
)

# Quem usou o material é `Emprestimo.id_pessoa`. Conta pessoas distintas, então
# quem pegou o mesmo material duas vezes vale uma. Só números: nenhuma tela de
# material mostra quem foram.
_PESSOAS_AJUDADAS = func.count(distinct(Emprestimo.id_pessoa))


def listar(
    db: Session,
    busca: str | None = None,
    apenas_disponiveis_emprestimo: bool = False,
    situacao: SituacaoMaterial | None = None,
    id_local: int | None = None,
    ordem: OrdemMateriais = "descricao",
    skip: int = 0,
    take: int = 50,
) -> tuple[list[Material], int]:
    consulta = select(Material).where(Material.ativo.is_not(False))
    if busca:
        termo = f"%{busca}%"
        consulta = consulta.where(
            or_(Material.descricao.ilike(termo), Material.numero_patrimonio.ilike(termo))
        )
    if apenas_disponiveis_emprestimo:
        consulta = consulta.where(Material.disponivel_emprestimo.is_(True))
    if situacao is not None:
        consulta = consulta.where(Material.situacao == situacao)
    if id_local is not None:
        consulta = consulta.where(Material.id_local == id_local)

    total = db.scalar(select(func.count()).select_from(consulta.subquery())) or 0

    uso = (
        select(EmprestimoItem.id_material, _PESSOAS_AJUDADAS.label("pessoas"))
        .join(Emprestimo, Emprestimo.id == EmprestimoItem.id_emprestimo)
        .where(Emprestimo.ativo.is_(True))
        .group_by(EmprestimoItem.id_material)
        .subquery()
    )
    pessoas = func.coalesce(uso.c.pessoas, 0)
    # O id no fim desempata nomes repetidos, para nada se repetir entre páginas.
    ordenacao = [Material.descricao, Material.id]
    if ordem == "mais_usados":
        ordenacao.insert(0, pessoas.desc())
    linhas = db.execute(
        consulta.add_columns(pessoas)
        .outerjoin(uso, uso.c.id_material == Material.id)
        .order_by(*ordenacao)
        .offset(skip)
        .limit(take)
    ).all()

    itens = []
    for material, pessoas_ajudadas in linhas:
        material.pessoas_ajudadas = pessoas_ajudadas  # atributo transiente, só da resposta
        itens.append(material)
    return itens, total


def anexar_uso(db: Session, material: Material) -> Material:
    """Anexa `pessoas_ajudadas` e `total_emprestimos` (atributos transientes)
    para o detalhe. Conta devolvidos e em aberto; empréstimo excluído, não."""
    pessoas, emprestimos = db.execute(
        select(_PESSOAS_AJUDADAS, func.count(distinct(Emprestimo.id)))
        .join(EmprestimoItem, EmprestimoItem.id_emprestimo == Emprestimo.id)
        .where(EmprestimoItem.id_material == material.id, Emprestimo.ativo.is_(True))
    ).one()
    material.pessoas_ajudadas = pessoas  # type: ignore[attr-defined]
    material.total_emprestimos = emprestimos  # type: ignore[attr-defined]
    return material


def buscar(db: Session, material_id: int) -> Material | None:
    return db.get(Material, material_id)


def criar(db: Session, dados: MaterialCreate) -> Material:
    material = Material(**dados.model_dump())
    db.add(material)
    db.commit()
    db.refresh(material)
    return material


def atualizar(db: Session, material: Material, dados: MaterialUpdate) -> Material:
    for campo, valor in dados.model_dump().items():
        setattr(material, campo, valor)
    db.commit()
    db.refresh(material)
    return material


def inativar(db: Session, material: Material) -> None:
    material.ativo = False
    db.commit()


def inutilizar(db: Session, material: Material, motivo_baixa: str | None) -> Material:
    """Marca o material como "Inutilizado" (situação fechada — ver
    schemas.SituacaoMaterial), diferente de `inativar`: o material continua
    aparecendo na listagem (só some da lista quem tem `ativo=False`), só
    deixa de estar disponível pra alocação/empréstimo."""
    material.situacao = "Inutilizado"
    material.disponivel_emprestimo = False
    material.motivo_baixa = motivo_baixa
    db.commit()
    db.refresh(material)
    return material


class MaterialInutilizado(Exception):
    pass


def alocar(db: Session, material: Material, id_local: int) -> Material:
    """Move o material pra outro `MaterialLocal` (ex.: Bazar) marcando a
    situação como "Alocado" — mesma ideia de `_sincronizar_situacao_material`
    em emprestimos/service.py (situação/local do material são sempre
    resultado de um evento, nunca texto livre digitado direto no
    cadastro). Material "Inutilizado" nunca pode ser realocado (baixa é
    definitiva, mesma regra de `_sincronizar_situacao_material`)."""
    if material.situacao == "Inutilizado":
        raise MaterialInutilizado
    material.situacao = "Alocado"
    material.id_local = id_local
    material.disponivel_emprestimo = False
    db.commit()
    db.refresh(material)
    return material


TIPOS_FOTO_PERMITIDOS = {"image/jpeg", "image/png", "image/webp"}
TAMANHO_MAXIMO_FOTO_BYTES = 5 * 1024 * 1024
TAMANHO_THUMB = (200, 200)
_FORMATO_PIL_POR_CONTENT_TYPE = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
}


class FotoInvalida(Exception):
    pass


def _gerar_thumbnail(conteudo: bytes, content_type: str) -> bytes:
    imagem = Image.open(io.BytesIO(conteudo))
    imagem.thumbnail(TAMANHO_THUMB)
    formato = _FORMATO_PIL_POR_CONTENT_TYPE[content_type]
    if formato == "JPEG" and imagem.mode in ("RGBA", "P"):
        # JPEG não suporta transparência — achata sobre fundo branco antes
        # de converter, senão o Pillow lança erro ao salvar.
        imagem = imagem.convert("RGB")
    buffer = io.BytesIO()
    imagem.save(buffer, format=formato)
    return buffer.getvalue()


def salvar_foto(db: Session, material: Material, conteudo: bytes, content_type: str | None) -> Material:
    if content_type not in TIPOS_FOTO_PERMITIDOS:
        raise FotoInvalida("Formato de imagem não suportado — envie JPEG, PNG ou WebP.")
    if len(conteudo) > TAMANHO_MAXIMO_FOTO_BYTES:
        raise FotoInvalida("Imagem maior que o limite permitido (5MB).")

    try:
        thumb = _gerar_thumbnail(conteudo, content_type)
    except Exception as exc:
        # Content-type declarado bate com a whitelist, mas o conteúdo não é
        # uma imagem decodificável de verdade (arquivo corrompido ou
        # content-type forjado) — o Pillow lança várias exceções diferentes
        # dependendo do caso, não só `UnidentifiedImageError`.
        raise FotoInvalida("Não foi possível processar o arquivo como imagem.") from exc

    material.foto = conteudo
    material.foto_content_type = content_type
    material.foto_thumb = thumb
    db.commit()
    db.refresh(material)
    return material


def remover_foto(db: Session, material: Material) -> None:
    material.foto = None
    material.foto_content_type = None
    material.foto_thumb = None
    db.commit()
