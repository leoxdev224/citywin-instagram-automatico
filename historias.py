"""Planificador de historias: una ejecución por minuto mediante systemd en Ubuntu."""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sqlite3
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
LOGGER = logging.getLogger("historias")


@dataclass(frozen=True)
class Trabajo:
    fecha: str
    slot: str
    instante: datetime
    grupo: str
    archivo: str
    url: str


def cargar_plan(carpeta: Path = BASE) -> tuple[dict, dict]:
    horarios = json.loads((carpeta / "horarios.json").read_text(encoding="utf-8"))
    catalogo = json.loads((carpeta / "catalogo.json").read_text(encoding="utf-8"))
    ZoneInfo(horarios["timezone"])
    if not 1 <= horarios["gracia_minutos"] <= 60:
        raise ValueError("gracia_minutos debe estar entre 1 y 60.")
    ids = set()
    for regla in horarios["publicaciones"]:
        if regla["id"] in ids or not re.fullmatch(r"[a-z0-9_]+", regla["id"]):
            raise ValueError("Los IDs de horarios deben ser únicos y usar letras minúsculas, números o _.")
        ids.add(regla["id"])
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", regla["hora"]):
            raise ValueError(f"Hora inválida: {regla['hora']}")
        desplazamiento = regla.get("desplazamiento_dias", 0)
        if type(desplazamiento) is not int or not -30 <= desplazamiento <= 30:
            raise ValueError("desplazamiento_dias debe ser un entero entre -30 y 30.")
        dias = catalogo["grupos"][regla["grupo"]]
        if set(dias) != {str(d) for d in range(1, 32)}:
            raise ValueError(f"El grupo {regla['grupo']} no tiene exactamente los 31 días.")
        for imagen in dias.values():
            if not imagen["url"].startswith("https://res.cloudinary.com/"):
                raise ValueError("El catálogo debe usar URLs HTTPS de Cloudinary.")
    return horarios, catalogo


def plan_del_dia(fecha: date, horarios: dict, catalogo: dict) -> list[Trabajo]:
    zona = ZoneInfo(horarios["timezone"])
    trabajos = []
    for regla in horarios["publicaciones"]:
        # Ciclo de 31 imágenes, independiente de la cantidad de días del mes.
        # Por ejemplo: día 20 + 15 posiciones selecciona la imagen 4.
        dia_imagen = (fecha.day - 1 + regla.get("desplazamiento_dias", 0)) % 31 + 1
        imagen = catalogo["grupos"][regla["grupo"]][str(dia_imagen)]
        instante = datetime.combine(fecha, time.fromisoformat(regla["hora"]), zona)
        trabajos.append(Trabajo(fecha.isoformat(), regla["id"], instante, regla["grupo"], imagen["archivo"], imagen["url"]))
    return sorted(trabajos, key=lambda trabajo: trabajo.instante)


def trabajos_pendientes(ahora: datetime, horarios: dict, catalogo: dict) -> list[Trabajo]:
    ahora = ahora.astimezone(ZoneInfo(horarios["timezone"]))
    margen = timedelta(minutes=horarios["gracia_minutos"])
    # Incluye ayer para una posible ventana de recuperación que cruce medianoche.
    planes = plan_del_dia(ahora.date() - timedelta(days=1), horarios, catalogo) + plan_del_dia(ahora.date(), horarios, catalogo)
    return [trabajo for trabajo in planes if timedelta() <= ahora - trabajo.instante < margen]


@contextmanager
def bloqueo(ruta: Path):
    """Un solo proceso por base de datos, incluso si se invoca manualmente."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("a+b") as archivo:
        if archivo.tell() == 0:
            archivo.write(b"0")
            archivo.flush()
        archivo.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(archivo.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Ya hay otra ejecución en curso.") from exc
        else:
            import fcntl
            try:
                fcntl.flock(archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Ya hay otra ejecución en curso.") from exc
        try:
            yield
        finally:
            archivo.seek(0)
            if os.name == "nt":
                msvcrt.locking(archivo.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(archivo, fcntl.LOCK_UN)


class Registro:
    def __init__(self, ruta: Path):
        ruta.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(ruta)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS publicaciones (
            cuenta TEXT NOT NULL, fecha TEXT NOT NULL, slot TEXT NOT NULL,
            url TEXT NOT NULL, estado TEXT NOT NULL DEFAULT 'pendiente',
            contenedor TEXT, media_id TEXT, error TEXT,
            actualizado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(cuenta, fecha, slot))""")
        self.db.commit()

    def obtener(self, cuenta: str, trabajo: Trabajo):
        self.db.execute("INSERT OR IGNORE INTO publicaciones(cuenta,fecha,slot,url) VALUES (?,?,?,?)", (cuenta, trabajo.fecha, trabajo.slot, trabajo.url))
        self.db.commit()
        return self.db.execute("SELECT * FROM publicaciones WHERE cuenta=? AND fecha=? AND slot=?", (cuenta, trabajo.fecha, trabajo.slot)).fetchone()

    def guardar(self, cuenta: str, trabajo: Trabajo, estado: str, *, contenedor=None, media_id=None, error=None):
        self.db.execute("""UPDATE publicaciones SET estado=?, contenedor=COALESCE(?,contenedor),
            media_id=COALESCE(?,media_id), error=?, actualizado=CURRENT_TIMESTAMP
            WHERE cuenta=? AND fecha=? AND slot=?""", (estado, contenedor, media_id, error, cuenta, trabajo.fecha, trabajo.slot))
        self.db.commit()

    def cerrar(self):
        self.db.close()


class MetaAPI:
    def __init__(self, cuenta: str, token: str, version: str, modo: str = "instagram"):
        if (cuenta and not cuenta.isdigit()) or not token or not re.fullmatch(r"v\d+\.\d+", version):
            raise ValueError("Completá META_ACCESS_TOKEN y META_GRAPH_VERSION (vN.0). INSTAGRAM_ACCOUNT_ID, cuando se define, debe ser numérico.")
        hosts = {"instagram": "graph.instagram.com", "facebook": "graph.facebook.com"}
        if modo not in hosts:
            raise ValueError("META_LOGIN_MODE debe ser instagram o facebook.")
        self.modo = modo
        self.cuenta = cuenta
        self.token = token
        self.base = f"https://{hosts[modo]}/{version}"
        self.http = requests.Session()
        self.http.headers.update({"Authorization": f"Bearer {token}"})

    def pedir(self, metodo: str, ruta: str, **datos) -> dict:
        try:
            # No hay reintentos automáticos de POST: publicar dos veces no es seguro.
            respuesta = self.http.request(metodo, f"{self.base}/{ruta}", timeout=(10, 45), **datos)
        except requests.RequestException as exc:
            raise RuntimeError(f"Fallo de conexión con Meta ({type(exc).__name__}).") from None
        try:
            cuerpo = respuesta.json()
        except ValueError:
            raise RuntimeError(f"Meta devolvió una respuesta inválida (HTTP {respuesta.status_code}).") from None
        if not respuesta.ok or "error" in cuerpo:
            error = cuerpo.get("error", {})
            mensaje = str(error.get("message", "Error de Meta")).replace(self.token, "[OCULTO]")
            raise RuntimeError(f"Meta HTTP {respuesta.status_code}, código {error.get('code', '?')}: {mensaje}")
        return cuerpo

    def identificar_cuenta(self) -> dict:
        if self.modo != "instagram":
            raise ValueError("identificar-cuenta utiliza Instagram Login. Con Facebook Login, obtener el ID de la cuenta mediante la página vinculada.")
        cuenta = self.pedir("GET", "me", params={"fields": "user_id,username"})
        identificador = str(cuenta.get("user_id") or cuenta.get("id") or "")
        if not identificador.isdigit() or not cuenta.get("username"):
            raise ValueError("Meta no devolvió un ID y usuario de Instagram válidos.")
        return {"id": identificador, "username": cuenta["username"]}

    def verificar_cuenta(self) -> dict:
        if not self.cuenta:
            raise ValueError("Completá INSTAGRAM_ACCOUNT_ID. Con Instagram Login, usar primero identificar-cuenta.")
        cuenta = self.identificar_cuenta() if self.modo == "instagram" else self.pedir("GET", self.cuenta, params={"fields": "id,username"})
        if str(cuenta.get("id", "")) != self.cuenta or not cuenta.get("username"):
            raise ValueError("El ID debe corresponder a una cuenta de Instagram accesible con este token.")
        return cuenta

    def crear(self, url: str) -> str:
        if not self.cuenta:
            raise ValueError("Completá INSTAGRAM_ACCOUNT_ID antes de crear una historia.")
        respuesta = self.pedir("POST", f"{self.cuenta}/media", data={"media_type": "STORIES", "image_url": url})
        return str(respuesta["id"])

    def estado(self, contenedor: str) -> str:
        return self.pedir("GET", contenedor, params={"fields": "status_code"})["status_code"]

    def publicar(self, contenedor: str) -> str:
        if not self.cuenta:
            raise ValueError("Completá INSTAGRAM_ACCOUNT_ID antes de publicar.")
        return str(self.pedir("POST", f"{self.cuenta}/media_publish", data={"creation_id": contenedor})["id"])


def procesar(trabajo: Trabajo, registro: Registro, api: MetaAPI) -> str:
    fila = registro.obtener(api.cuenta, trabajo)
    estado = fila["estado"]
    if estado == "publicada":
        return "ya_publicada"
    if estado == "fallida":
        LOGGER.error("Requiere revisión: %s %s: %s", trabajo.fecha, trabajo.slot, fila["error"])
        return "fallida"
    contenedor = fila["contenedor"]
    if not contenedor:
        # Solo se crea un contenedor; una interrupción aquí no publica nada.
        contenedor = api.crear(fila["url"])
        registro.guardar(api.cuenta, trabajo, "preparada", contenedor=contenedor)
    remoto = api.estado(contenedor)
    if remoto == "PUBLISHED":
        registro.guardar(api.cuenta, trabajo, "publicada")
        LOGGER.info("Publicación confirmada por Meta: %s %s", trabajo.fecha, trabajo.slot)
        return "publicada"
    if estado in {"publicando", "incierta"}:
        # La petición previa pudo llegar a Meta aunque se perdiera la respuesta.
        # Se consulta el mismo contenedor, sin volver a enviar media_publish.
        registro.guardar(api.cuenta, trabajo, "incierta", error="Respuesta de publicación sin confirmar; revisar contenedor en Meta.")
        LOGGER.error("Publicación sin confirmar, no se repite: %s %s", trabajo.fecha, trabajo.slot)
        return "incierta"
    if remoto in {"ERROR", "EXPIRED"}:
        registro.guardar(api.cuenta, trabajo, "fallida", error=f"Contenedor {remoto}")
        LOGGER.error("Contenedor %s para %s", remoto, trabajo.slot)
        return "fallida"
    if remoto != "FINISHED":
        LOGGER.info("Contenedor pendiente (%s): %s", remoto, trabajo.slot)
        return "pendiente"
    # Se confirma en disco ANTES de la petición externa para resistir reinicios.
    registro.guardar(api.cuenta, trabajo, "publicando")
    try:
        media_id = api.publicar(contenedor)
    except Exception:
        registro.guardar(api.cuenta, trabajo, "incierta", error="Meta no confirmó la publicación. No se repite automáticamente.")
        raise
    registro.guardar(api.cuenta, trabajo, "publicada", media_id=media_id)
    LOGGER.info("Historia publicada: %s %s | media_id=%s", trabajo.fecha, trabajo.slot, media_id)
    return "publicada"


def crear_api() -> MetaAPI:
    return MetaAPI(
        *(os.getenv(nombre, "").strip() for nombre in ("INSTAGRAM_ACCOUNT_ID", "META_ACCESS_TOKEN", "META_GRAPH_VERSION")),
        modo=os.getenv("META_LOGIN_MODE", "instagram").strip().lower(),
    )


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s", stream=sys.stdout)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, default=BASE / ".env")
    sub = parser.add_subparsers(dest="comando", required=True)
    plan = sub.add_parser("plan", help="Muestra las siete historias de una fecha, sin publicar.")
    plan.add_argument("--fecha", type=date.fromisoformat)
    ejecutar = sub.add_parser("ejecutar", help="Procesa horarios vencidos dentro de la ventana de recuperación.")
    modo = ejecutar.add_mutually_exclusive_group()
    modo.add_argument("--simular", action="store_true")
    modo.add_argument("--publicar", action="store_true")
    ejecutar.add_argument("--ahora", help="Fecha/hora ISO para pruebas; permitido solo en simulación.")
    sub.add_parser("verificar-cuenta", help="Consulta la cuenta en Meta; no publica contenido.")
    sub.add_parser("identificar-cuenta", help="Obtiene el ID de Instagram del token de Instagram Login, sin publicar.")
    sub.add_parser("estado", help="Muestra el registro local de publicaciones.")
    args = parser.parse_args(argv)
    try:
        load_dotenv(args.env, override=False, encoding="utf-8-sig")
        horarios, catalogo = cargar_plan()
        zona = ZoneInfo(horarios["timezone"])
        ahora = datetime.now(zona)
        ruta_db = Path(os.getenv("BASE_DATOS", "data/publicaciones.sqlite3"))
        if not ruta_db.is_absolute():
            ruta_db = BASE / ruta_db
        if args.comando == "plan":
            for trabajo in plan_del_dia(args.fecha or ahora.date(), horarios, catalogo):
                print(f"{trabajo.instante.isoformat()} | {trabajo.slot} | {trabajo.archivo}\n  {trabajo.url}")
            return 0
        if args.comando == "identificar-cuenta":
            cuenta = crear_api().identificar_cuenta()
            print(f"Cuenta: @{cuenta['username']}")
            print(f"INSTAGRAM_ACCOUNT_ID={cuenta['id']}")
            return 0
        if args.comando == "verificar-cuenta":
            cuenta = crear_api().verificar_cuenta()
            print(f"Cuenta accesible: @{cuenta['username']} | id={cuenta['id']}")
            print("Esta consulta no publica ni certifica todos los permisos de publicación de historias.")
            return 0
        if args.comando == "estado":
            if not ruta_db.exists():
                print("Todavía no hay publicaciones registradas.")
                return 0
            registro = Registro(ruta_db)
            try:
                for fila in registro.db.execute("SELECT fecha,slot,estado,media_id,error FROM publicaciones ORDER BY fecha DESC,slot LIMIT 100"):
                    print(dict(fila))
            finally:
                registro.cerrar()
            return 0
        if args.ahora:
            if args.publicar:
                raise ValueError("--ahora solo se permite en simulación.")
            ahora = datetime.fromisoformat(args.ahora)
            if ahora.tzinfo is None:
                ahora = ahora.replace(tzinfo=zona)
        trabajos = trabajos_pendientes(ahora, horarios, catalogo)
        if not args.publicar:
            for trabajo in trabajos:
                LOGGER.info("SIMULACIÓN | %s | %s | %s", trabajo.instante.isoformat(), trabajo.slot, trabajo.archivo)
            LOGGER.info("Simulación: %d historias pendientes. Sin llamadas a Meta ni cambios en SQLite.", len(trabajos))
            return 0
        if os.getenv("ACTIVAR_PUBLICACION", "false").strip().lower() != "true":
            raise ValueError("Publicación desactivada: configurar ACTIVAR_PUBLICACION=true después de verificar la cuenta y el plan.")
        if not trabajos:
            return 0
        api = crear_api()
        api.verificar_cuenta()
        fallos = 0
        with bloqueo(ruta_db.with_suffix(".lock")):
            registro = Registro(ruta_db)
            try:
                for trabajo in trabajos:
                    try:
                        resultado = procesar(trabajo, registro, api)
                        fallos += resultado in {"fallida", "incierta"}
                    except Exception as exc:
                        fallos += 1
                        LOGGER.error("Error en %s %s: %s", trabajo.fecha, trabajo.slot, str(exc).replace(api.token, "[OCULTO]"))
            finally:
                registro.cerrar()
        return 1 if fallos else 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        mensaje = str(exc)
        token = os.getenv("META_ACCESS_TOKEN", "")
        LOGGER.error("%s", mensaje.replace(token, "[OCULTO]") if token else mensaje)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
