"""Exporta las rutas ya subidas a Cloudinary; no realiza subidas ni llamadas API."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
GRUPOS = ("bono_manana", "bono_tarde", "bono_noche", "estamos_activos", "faltan_30", "extra")


def normalizar(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.upper()) if not unicodedata.combining(c))


def generar(origen: Path, cloud_name: str, raiz: str) -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", cloud_name):
        raise ValueError("CLOUDINARY_CLOUD_NAME inválido o vacío.")
    if not origen.is_dir():
        raise ValueError("La carpeta de imágenes no existe.")
    grupos = {grupo: {} for grupo in GRUPOS}
    for archivo in sorted(origen.rglob("*")):
        if archivo.is_symlink() or not archivo.is_file() or archivo.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            continue
        relativo = archivo.relative_to(origen)
        carpeta = relativo.parts[0]
        nombre = normalizar(archivo.stem)
        if carpeta == "bono_100":
            # También admite la variante existente '29 MAÑANAA.png'.
            turnos = [t for t in ("MANANA", "TARDE", "NOCHE") if t in nombre]
            if len(turnos) != 1:
                raise ValueError(f"No se puede determinar el turno: {relativo}")
            grupo = "bono_" + turnos[0].lower()
        elif carpeta in {"estamos_activos", "faltan_30", "extra"}:
            grupo = carpeta
        else:
            raise ValueError(f"Carpeta sin regla de clasificación: {carpeta}")
        numeros = re.findall(r"\d+", archivo.stem)
        if len(numeros) != 1 or not 1 <= int(numeros[0]) <= 31:
            raise ValueError(f"No se puede determinar el día: {relativo}")
        dia = str(int(numeros[0]))
        if dia in grupos[grupo]:
            raise ValueError(f"Hay dos imágenes para {grupo}, día {dia}.")
        # Debe coincidir exactamente con destino_remoto() del uploader original.
        identificador = f"{archivo.stem}__{archivo.suffix[1:]}"
        public_id = "/".join((raiz.strip("/"), *relativo.parent.parts, identificador))
        url = f"https://res.cloudinary.com/{cloud_name}/image/upload/f_jpg,q_85/{quote(public_id, safe='/')}.jpg"
        grupos[grupo][dia] = {"archivo": relativo.as_posix(), "public_id": public_id, "url": url}
    for grupo, dias in grupos.items():
        faltantes = sorted(set(range(1, 32)) - {int(d) for d in dias})
        if faltantes:
            raise ValueError(f"Faltan días en {grupo}: {faltantes}")
    return {"version": 1, "cloud_name": cloud_name, "grupos": grupos}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origen", type=Path, required=True)
    parser.add_argument("--env-cloudinary", type=Path, required=True)
    parser.add_argument("--salida", type=Path, default=BASE / "catalogo.json")
    args = parser.parse_args()
    load_dotenv(args.env_cloudinary, override=False, encoding="utf-8-sig")
    resultado = generar(args.origen, os.getenv("CLOUDINARY_CLOUD_NAME", ""), os.getenv("CLOUDINARY_CARPETA_RAIZ", "citywin_historias"))
    args.salida.write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Catálogo generado: {sum(len(g) for g in resultado['grupos'].values())} imágenes, 31 días por grupo.")


if __name__ == "__main__":
    main()
