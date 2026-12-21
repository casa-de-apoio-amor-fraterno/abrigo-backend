r"""Importa as fotos do sistema legado (`pessoas\<id_pessoa>.bmp`) para `pessoa.foto`.

Uso:
    python -m app.scripts.importar_fotos <pasta> [--confirmar]

Sem `--confirmar`, roda em modo dry-run: só conta quantas fotos seriam
importadas. Cada BMP é convertido para JPEG (qualidade 85) para caber no
limite de 5MB e ocupar bem menos espaço no banco. Fotos de pessoas que não
existem no banco, ou arquivos ilegíveis, são ignorados e listados no final.
Pessoas que já têm foto não são sobrescritas.
"""

import io
import sys
from pathlib import Path

from PIL import Image
from sqlalchemy import select

from app.core.database import SessionLocal
from app.features.estados.models import Estado  # noqa: F401 - registra FKs no mapper
from app.features.hospitais.models import Hospital  # noqa: F401
from app.features.municipios.models import Municipio  # noqa: F401
from app.features.pessoas.models import Pessoa


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    pasta = Path(sys.argv[1])
    confirmar = "--confirmar" in sys.argv
    importadas, ja_tinham, sem_pessoa, ilegiveis = 0, 0, [], []

    with SessionLocal() as db:
        existentes = {
            id_pessoa: tem_foto
            for id_pessoa, tem_foto in db.execute(
                select(Pessoa.id, Pessoa.foto.is_not(None))
            )
        }
        for arquivo in sorted(pasta.glob("*.bmp"), key=lambda a: int(a.stem) if a.stem.isdigit() else 0):
            if not arquivo.stem.isdigit():
                continue
            id_pessoa = int(arquivo.stem)
            if id_pessoa not in existentes:
                sem_pessoa.append(arquivo.name)
                continue
            if existentes[id_pessoa]:
                ja_tinham += 1
                continue
            try:
                with Image.open(arquivo) as imagem:
                    buffer = io.BytesIO()
                    imagem.convert("RGB").save(buffer, format="JPEG", quality=85)
            except Exception as erro:  # noqa: BLE001 - arquivo legado corrompido
                ilegiveis.append(f"{arquivo.name}: {erro}")
                continue
            if confirmar:
                pessoa = db.get(Pessoa, id_pessoa)
                pessoa.foto = buffer.getvalue()
                pessoa.foto_content_type = "image/jpeg"
                if importadas % 100 == 99:
                    db.commit()
            importadas += 1
        if confirmar:
            db.commit()

    verbo = "importada(s)" if confirmar else "seriam importada(s)"
    print(f"{importadas} foto(s) {verbo}; {ja_tinham} já existia(m); "
          f"{len(sem_pessoa)} sem pessoa no banco; {len(ilegiveis)} ilegível(is).")
    for item in sem_pessoa[:20] + ilegiveis[:20]:
        print("  -", item)
    if not confirmar:
        print("Modo dry-run — rode com --confirmar para gravar.")


if __name__ == "__main__":
    main()
