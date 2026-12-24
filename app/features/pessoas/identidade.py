"""Nome e CPF da pessoa, gravados sempre junto com o cadastro único do CAAF.

O Abrigo guarda o código da pessoa no CAAF (`caaf_id`) e uma cópia do nome e do
CPF, para buscar rápido. Regras em `pessoa.legacy.md`."""

from collections import Counter
from typing import Literal

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.features.auth.token import CaafIndisponivel
from app.features.pessoas import pessoa_caaf
from app.features.pessoas.models import Pessoa
from app.shared.cpf import cpf_valido, sem_pontuacao

ProblemaCpf = Literal["invalido", "repetido"]


class CpfEmUso(Exception):
    pass


class CpfInvalido(Exception):
    pass


def _tem_outra_ativa(db: Session, pessoa: Pessoa) -> bool:
    consulta = select(Pessoa.id).where(
        Pessoa.cpf == pessoa.cpf, Pessoa.id != pessoa.id, Pessoa.ativo.is_(True)
    )
    return db.scalar(consulta.limit(1)) is not None


def problemas_de_cpf(db: Session) -> dict[int, ProblemaCpf]:
    """Fichas ativas que a equipe precisa conferir: as que `_ligar` não ligaria."""
    linhas = db.execute(
        select(Pessoa.id, Pessoa.cpf).where(Pessoa.ativo.is_(True), Pessoa.cpf.is_not(None))
    )
    cpfs = {id_: cpf for id_, bruto in linhas if (cpf := sem_pontuacao(bruto))}
    vezes = Counter(cpfs.values())
    problemas: dict[int, ProblemaCpf] = {}
    for id_, cpf in cpfs.items():
        if not cpf_valido(cpf):
            problemas[id_] = "invalido"
        elif vezes[cpf] > 1:
            problemas[id_] = "repetido"
    return problemas


def _copiar(db: Session, pessoa: Pessoa, do_caaf: pessoa_caaf.PessoaCaaf) -> None:
    if pessoa.caaf_id != do_caaf.id:
        dona = db.scalar(select(Pessoa).where(Pessoa.caaf_id == do_caaf.id))
        if dona is not None:
            if dona.ativo:
                raise CpfEmUso
            # Ficha desativada: a ligação passa para a que está em uso.
            dona.caaf_id = None
            db.flush()
    pessoa.caaf_id = do_caaf.id
    pessoa.nome = do_caaf.nome
    pessoa.cpf = do_caaf.documento


def _ligar(
    db: Session, pessoa: Pessoa, cpf_aceito: str | None, nome_conferido: bool, token: str
) -> None:
    if pessoa.cpf:
        problema = None
        if not cpf_valido(pessoa.cpf):
            problema = CpfInvalido
        elif _tem_outra_ativa(db, pessoa):
            problema = CpfEmUso
        if problema and pessoa.cpf != cpf_aceito:
            raise problema
        if problema and pessoa.caaf_id is None:
            # Cadastro antigo: continua podendo ser salvo, mas só é ligado quando
            # a equipe corrigir o CPF ou desativar a ficha em dobro.
            return
    _copiar(
        db,
        pessoa,
        pessoa_caaf.salvar(pessoa.caaf_id, pessoa.nome, pessoa.cpf, nome_conferido, token),
    )
    try:
        db.flush()
    except IntegrityError as exc:
        # Dois cadastros ao mesmo tempo com o mesmo CPF.
        raise CpfEmUso from exc


def ligar(
    db: Session,
    pessoa: Pessoa,
    *,
    cpf_aceito: str | None = None,
    nome_conferido: bool = False,
    token: str,
) -> None:
    """Chamar depois do `flush` e antes do `commit`: o que o banco daqui recusar
    não pode ficar gravado no CAAF. Se falhar, desfaz a transação inteira.

    `cpf_aceito` é o CPF que a pessoa já tinha, tolerado mesmo com problema."""
    try:
        _ligar(db, pessoa, sem_pontuacao(cpf_aceito), nome_conferido, token)
    except Exception:
        db.rollback()
        raise


def atualizar_copia(db: Session, pessoa: Pessoa, token: str) -> Pessoa:
    """Traz a correção de nome feita em outro setor. É assim que ela chega aqui."""
    if pessoa.caaf_id is None:
        return pessoa
    antes = (pessoa.caaf_id, pessoa.nome, pessoa.cpf)
    lida = pessoa_caaf.ler(pessoa.caaf_id, token)
    if lida is None or (lida.id, lida.nome, lida.documento) == antes:
        return pessoa
    # Alguém pode ter salvado a ficha durante a leitura: aí o que foi lido é velho.
    db.refresh(pessoa, with_for_update=True)
    if lida.id == pessoa.caaf_id and (pessoa.caaf_id, pessoa.nome, pessoa.cpf) == antes:
        pessoa.nome, pessoa.cpf = lida.nome, lida.documento
    db.commit()
    return pessoa


ERROS = (
    CpfEmUso,
    CpfInvalido,
    pessoa_caaf.NomeDiferente,
    pessoa_caaf.DadosRecusados,
    pessoa_caaf.AcessoRecusado,
    CaafIndisponivel,
)


def resposta_de_erro(exc: Exception) -> JSONResponse:
    """Para os routers. O `codigo` permite à tela oferecer a confirmação."""
    match exc:
        case CpfEmUso():
            raise HTTPException(409, "Já existe uma pessoa com este CPF") from exc
        case CpfInvalido():
            raise HTTPException(422, "CPF inválido. Confira os números.") from exc
        case pessoa_caaf.NomeDiferente():
            # Não diz de onde vem o outro nome: a pessoa pode ser de outro setor.
            return JSONResponse(
                status_code=409,
                content={
                    "codigo": "nome_diferente",
                    "detail": "O nome não confere com este CPF. Confira os dois.",
                },
            )
        case pessoa_caaf.DadosRecusados():
            raise HTTPException(422, "Confira o nome e o CPF.") from exc
        case pessoa_caaf.AcessoRecusado(status=401):
            raise HTTPException(401, "Sessão inválida ou expirada") from exc
        case pessoa_caaf.AcessoRecusado():
            raise HTTPException(403, "Sem acesso ao Abrigo") from exc
        case _:
            raise HTTPException(
                503, "O CAAF está fora do ar e o cadastro não foi salvo. Tente de novo."
            ) from exc
