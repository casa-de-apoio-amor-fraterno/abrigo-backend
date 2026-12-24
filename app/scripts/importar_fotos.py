r"""Importa as fotos do sistema legado (`pessoas\<id_pessoa>.bmp` ou `.jpg`) para `pessoa.foto`.

Uso:
    python -m app.scripts.importar_fotos <pasta> [--confirmar]

Sem `--confirmar`, roda em modo dry-run: só conta quantas fotos seriam
importadas. Cada imagem é gravada como JPEG (qualidade 85, até 1600 pixels)
para caber no limite de 5MB e ocupar menos espaço no banco. Se a pessoa tiver
mais de um arquivo (`12.bmp` e `12.jpg`), vale o mais recente. Fotos de pessoas
que não existem no banco, arquivos ilegíveis e arquivos com outro nome ou
formato são ignorados e listados no final.
Pessoas que já têm foto não são sobrescritas.
"""

import io
import sys
from pathlib import Path

from PIL import Image, ImageOps
from sqlalchemy import select

from app.core.database import SessionLocal
from app.features.estados.models import Estado  # noqa: F401 - registra FKs no mapper
from app.features.hospitais.models import Hospital  # noqa: F401
from app.features.municipios.models import Municipio  # noqa: F401
from app.features.pessoas.models import Pessoa

EXTENSOES = {".bmp", ".jpg", ".jpeg"}
LADO_MAXIMO = 1600


def separar(pasta: Path) -> tuple[dict[int, Path], list[str]]:
    """A foto de cada pessoa e os arquivos que não deu para aproveitar."""
    fotos: dict[int, Path] = {}
    fora: list[str] = []
    for arquivo in sorted(pasta.iterdir()):
        nome = arquivo.stem
        if (
            not arquivo.is_file()
            or arquivo.suffix.lower() not in EXTENSOES
            or not (nome.isascii() and nome.isdigit())
        ):
            fora.append(arquivo.name)
            continue
        atual = fotos.get(int(nome))
        if atual is None or arquivo.stat().st_mtime > atual.stat().st_mtime:
            fotos[int(nome)] = arquivo
    return fotos, fora


def em_jpeg(arquivo: Path) -> bytes:
    with Image.open(arquivo) as original:
        # Foto de celular guarda a rotação à parte, e ela se perderia ao regravar.
        imagem = ImageOps.exif_transpose(original).convert("RGB")
    imagem.thumbnail((LADO_MAXIMO, LADO_MAXIMO))
    buffer = io.BytesIO()
    imagem.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    pasta = Path(sys.argv[1])
    if not pasta.is_dir():
        sys.exit(f"Pasta não encontrada: {pasta}")
    fotos, fora = separar(pasta)
    confirmar = "--confirmar" in sys.argv
    importadas, ja_tinham, sem_pessoa, ilegiveis = 0, 0, [], []

    with SessionLocal() as db:
        existentes = {
            id_pessoa: tem_foto
            for id_pessoa, tem_foto in db.execute(
                select(Pessoa.id, Pessoa.foto.is_not(None))
            )
        }
        for id_pessoa, arquivo in sorted(fotos.items()):
            if id_pessoa not in existentes:
                sem_pessoa.append(arquivo.name)
                continue
            if existentes[id_pessoa]:
                ja_tinham += 1
                continue
            try:
                foto = em_jpeg(arquivo)
            except Exception as erro:  # noqa: BLE001 - arquivo legado corrompido
                ilegiveis.append(f"{arquivo.name}: {erro}")
                continue
            if confirmar:
                pessoa = db.get(Pessoa, id_pessoa)
                pessoa.foto = foto
                pessoa.foto_content_type = "image/jpeg"
                if importadas % 100 == 99:
                    db.commit()
            importadas += 1
        if confirmar:
            db.commit()

    verbo = "importada(s)" if confirmar else "seriam importada(s)"
    print(f"{importadas} foto(s) {verbo}; {ja_tinham} já existia(m); "
          f"{len(sem_pessoa)} sem pessoa no banco; {len(ilegiveis)} ilegível(is); "
          f"{len(fora)} com outro nome ou formato.")
    for item in sem_pessoa[:20] + ilegiveis[:20] + fora[:20]:
        print("  -", item)
    if not confirmar:
        print("Modo dry-run — rode com --confirmar para gravar.")


if __name__ == "__main__":
    main()
