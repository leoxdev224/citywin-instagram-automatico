"""Pruebas sin credenciales ni llamadas de red."""
import io
import copy
import json
import os
from contextlib import redirect_stdout
from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

import generar_catalogo
import historias as app


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.horarios, cls.catalogo = app.cargar_plan()

    def test_ocho_horarios_exactos(self):
        plan = app.plan_del_dia(date(2026, 10, 31), self.horarios, self.catalogo)
        self.assertEqual([t.instante.strftime("%H:%M") for t in plan], ["01:00", "02:30", "07:00", "12:00", "15:00", "16:30", "20:00", "21:30"])
        self.assertEqual([t.grupo for t in plan], ["bono_noche", "faltan_30", "estamos_activos", "bono_manana", "extra", "estamos_activos", "bono_tarde", "faltan_30"])
        for trabajo in plan:
            dia = "15" if trabajo.slot in {"activos_tarde", "faltan_noche"} else "31"
            self.assertEqual(trabajo.url, self.catalogo["grupos"][trabajo.grupo][dia]["url"])
        self.assertTrue(all(t.instante.utcoffset().total_seconds() == -10800 for t in plan))

    def test_31_dias_y_urls_originales(self):
        for dia in range(1, 32):
            plan = app.plan_del_dia(date(2026, 10, dia), self.horarios, self.catalogo)
            self.assertEqual(len(plan), 8)
            self.assertEqual(len({t.slot for t in plan}), 8)
            self.assertTrue(all("f_jpg,q_85/" in t.url and t.url.endswith(".jpg") for t in plan))
        dia29 = app.plan_del_dia(date(2026, 10, 29), self.horarios, self.catalogo)
        manana = next(t for t in dia29 if t.slot == "bono_manana")
        self.assertIn("MAÑANAA", manana.archivo)
        self.assertIn("MA%C3%91ANAA", manana.url)
        self.assertEqual(sum(len(g) for g in self.catalogo["grupos"].values()), 186)

    def test_segundas_publicaciones_desplazadas_y_vuelta_al_inicio(self):
        casos = [(1, 16), (16, 31), (17, 1), (20, 4), (31, 15)]
        for dia, segundo_dia in casos:
            plan = {t.slot: t for t in app.plan_del_dia(date(2026, 10, dia), self.horarios, self.catalogo)}
            for grupo, primera, segunda in (
                ("estamos_activos", "activos_manana", "activos_tarde"),
                ("faltan_30", "faltan_madrugada", "faltan_noche"),
            ):
                with self.subTest(dia=dia, grupo=grupo):
                    self.assertEqual(plan[primera].url, self.catalogo["grupos"][grupo][str(dia)]["url"])
                    self.assertEqual(plan[segunda].url, self.catalogo["grupos"][grupo][str(segundo_dia)]["url"])
                    self.assertEqual(plan[primera].fecha, plan[segunda].fecha)

    def test_rotacion_recorre_31_imagenes_sin_repetir_en_el_dia(self):
        usadas = {"activos_tarde": set(), "faltan_noche": set()}
        for dia in range(1, 32):
            plan = {t.slot: t for t in app.plan_del_dia(date(2026, 10, dia), self.horarios, self.catalogo)}
            self.assertNotEqual(plan["activos_manana"].url, plan["activos_tarde"].url)
            self.assertNotEqual(plan["faltan_madrugada"].url, plan["faltan_noche"].url)
            for slot in usadas:
                usadas[slot].add(plan[slot].url)
            self.assertEqual(plan["extra_diario"].url, self.catalogo["grupos"]["extra"][str(dia)]["url"])
        self.assertEqual({slot: len(urls) for slot, urls in usadas.items()}, {"activos_tarde": 31, "faltan_noche": 31})

    def test_febrero_usa_el_mismo_catalogo_de_31(self):
        plan = {t.slot: t for t in app.plan_del_dia(date(2026, 2, 28), self.horarios, self.catalogo)}
        self.assertEqual(plan["activos_manana"].url, self.catalogo["grupos"]["estamos_activos"]["28"]["url"])
        self.assertEqual(plan["activos_tarde"].url, self.catalogo["grupos"]["estamos_activos"]["12"]["url"])

    def test_extra_se_publica_una_vez_y_respeta_ventana(self):
        for dia in (1, 20, 31):
            with self.subTest(dia=dia):
                plan = app.plan_del_dia(date(2026, 10, dia), self.horarios, self.catalogo)
                extra = [t for t in plan if t.grupo == "extra"]
                self.assertEqual(len(extra), 1)
                self.assertEqual(extra[0].instante.strftime("%H:%M"), "15:00")
                self.assertEqual(extra[0].url, self.catalogo["grupos"]["extra"][str(dia)]["url"])
        for hora, cantidad in (("14:59:59", 0), ("15:00:00", 1), ("15:14:59", 1), ("15:15:00", 0)):
            with self.subTest(hora=hora):
                pendientes = app.trabajos_pendientes(datetime.fromisoformat(f"2026-10-20T{hora}-03:00"), self.horarios, self.catalogo)
                self.assertEqual(len(pendientes), cantidad)
                if pendientes:
                    self.assertEqual(pendientes[0].slot, "extra_diario")

    def test_rechaza_desplazamientos_invalidos(self):
        for desplazamiento in (31, -31, 1.5, "15", True):
            with self.subTest(desplazamiento=desplazamiento), tempfile.TemporaryDirectory() as carpeta:
                h = copy.deepcopy(self.horarios)
                h["publicaciones"][0]["desplazamiento_dias"] = desplazamiento
                Path(carpeta, "horarios.json").write_text(json.dumps(h), encoding="utf-8")
                Path(carpeta, "catalogo.json").write_text(json.dumps(self.catalogo), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "desplazamiento_dias"):
                    app.cargar_plan(Path(carpeta))

    def test_ventana_y_timezone(self):
        def pendientes(iso):
            return app.trabajos_pendientes(datetime.fromisoformat(iso), self.horarios, self.catalogo)
        self.assertEqual(pendientes("2026-10-21T00:59:59-03:00"), [])
        self.assertEqual(pendientes("2026-10-21T01:00:00-03:00")[0].slot, "bono_noche")
        self.assertEqual(len(pendientes("2026-10-21T04:10:00+00:00")), 1)
        self.assertEqual(pendientes("2026-10-21T01:15:00-03:00"), [])
        self.assertEqual(pendientes("2026-10-21T05:00:00-03:00"), [])

    def test_mes_nuevo_y_fecha_completa(self):
        anterior = app.plan_del_dia(date(2026, 10, 31), self.horarios, self.catalogo)[0]
        nuevo = app.plan_del_dia(date(2026, 11, 1), self.horarios, self.catalogo)[0]
        self.assertEqual(anterior.fecha, "2026-10-31")
        self.assertEqual(nuevo.fecha, "2026-11-01")
        self.assertIn("1 NOCHE", nuevo.archivo)

    def test_simulacion_no_usa_api_ni_db(self):
        with patch.object(app, "crear_api") as api, patch.object(app, "Registro") as registro, redirect_stdout(io.StringIO()):
            self.assertEqual(app.main(["ejecutar", "--simular", "--ahora", "2026-10-31T16:30:00-03:00"]), 0)
            api.assert_not_called()
            registro.assert_not_called()

    def test_no_se_permite_fecha_falsa_publicando(self):
        with patch.object(app, "crear_api") as api:
            self.assertEqual(app.main(["ejecutar", "--publicar", "--ahora", "2026-10-31T16:30:00-03:00"]), 1)
            api.assert_not_called()


class PublicacionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ruta = Path(self.tmp.name) / "estado.sqlite3"
        self.registro = app.Registro(self.ruta)
        self.addCleanup(lambda: self.registro.cerrar())
        h, c = app.cargar_plan()
        self.trabajo = app.plan_del_dia(date(2026, 10, 21), h, c)[0]
        self.api = Mock(cuenta="123")
        self.api.crear.return_value = "contenedor1"
        self.api.estado.return_value = "FINISHED"
        self.api.publicar.return_value = "media1"

    def test_no_duplicar_al_repetir_y_reabrir(self):
        self.assertEqual(app.procesar(self.trabajo, self.registro, self.api), "publicada")
        self.registro.cerrar()
        self.registro = app.Registro(self.ruta)
        self.assertEqual(app.procesar(self.trabajo, self.registro, self.api), "ya_publicada")
        self.api.publicar.assert_called_once_with("contenedor1")
        self.api.crear.assert_called_once()

    def test_estado_se_guarda_antes_del_post(self):
        def publicar(contenedor):
            fila = self.registro.obtener(self.api.cuenta, self.trabajo)
            self.assertEqual(fila["estado"], "publicando")
            self.assertEqual(fila["contenedor"], contenedor)
            return "media1"
        self.api.publicar.side_effect = publicar
        app.procesar(self.trabajo, self.registro, self.api)

    def test_timeout_no_repite_post_y_puede_confirmar(self):
        self.api.publicar.side_effect = RuntimeError("Conexión interrumpida")
        with self.assertRaises(RuntimeError):
            app.procesar(self.trabajo, self.registro, self.api)
        self.assertEqual(app.procesar(self.trabajo, self.registro, self.api), "incierta")
        self.api.publicar.assert_called_once()
        self.api.estado.return_value = "PUBLISHED"
        self.assertEqual(app.procesar(self.trabajo, self.registro, self.api), "publicada")
        self.api.publicar.assert_called_once()

    def test_recuperacion_despues_de_reinicio_tras_publicar(self):
        self.registro.obtener(self.api.cuenta, self.trabajo)
        self.registro.guardar(self.api.cuenta, self.trabajo, "publicando", contenedor="previo")
        self.api.estado.return_value = "PUBLISHED"
        self.assertEqual(app.procesar(self.trabajo, self.registro, self.api), "publicada")
        self.api.publicar.assert_not_called()
        self.api.crear.assert_not_called()

    def test_procesamiento_pendiente_reutiliza_contenedor(self):
        self.api.estado.return_value = "IN_PROGRESS"
        self.assertEqual(app.procesar(self.trabajo, self.registro, self.api), "pendiente")
        self.api.estado.return_value = "FINISHED"
        self.assertEqual(app.procesar(self.trabajo, self.registro, self.api), "publicada")
        self.api.crear.assert_called_once()

    def test_contenedor_fallido_no_publica(self):
        self.api.estado.return_value = "ERROR"
        self.assertEqual(app.procesar(self.trabajo, self.registro, self.api), "fallida")
        self.api.publicar.assert_not_called()

    def test_dos_horarios_del_mismo_grupo_publican_imagenes_distintas(self):
        h, c = app.cargar_plan()
        activos = [t for t in app.plan_del_dia(date(2026, 10, 21), h, c) if t.grupo == "estamos_activos"]
        self.assertNotEqual(activos[0].url, activos[1].url)
        for trabajo in activos:
            app.procesar(trabajo, self.registro, self.api)
        self.assertEqual(self.api.publicar.call_count, 2)

    def test_dos_procesos_no_corren_juntos(self):
        ruta = Path(self.tmp.name) / "proceso.lock"
        with app.bloqueo(ruta):
            with self.assertRaises(RuntimeError):
                with app.bloqueo(ruta):
                    self.fail("No debe permitir dos bloqueos")
        with app.bloqueo(ruta):
            pass


class ApiTests(unittest.TestCase):
    def test_hosts_segun_tipo_de_login(self):
        self.assertEqual(app.MetaAPI("123", "prueba", "v26.0").base, "https://graph.instagram.com/v26.0")
        self.assertEqual(app.MetaAPI("123", "prueba", "v26.0", "facebook").base, "https://graph.facebook.com/v26.0")
        with self.assertRaises(ValueError):
            app.MetaAPI("123", "prueba", "v26.0", "otro")

    def test_descubre_cuenta_sin_configurar_id(self):
        api = app.MetaAPI("", "prueba", "v26.0")
        api.pedir = Mock(return_value={"id": "999", "user_id": "123", "username": "citywin"})
        self.assertEqual(api.identificar_cuenta(), {"id": "123", "username": "citywin"})
        api.pedir.assert_called_once_with("GET", "me", params={"fields": "user_id,username"})
        with self.assertRaises(ValueError):
            api.crear("https://example.test/imagen.jpg")
        with self.assertRaises(ValueError):
            api.publicar("456")

    def test_instagram_verifica_id_del_token(self):
        api = app.MetaAPI("123", "prueba", "v26.0")
        api.pedir = Mock(return_value={"user_id": "123", "username": "citywin"})
        self.assertEqual(api.verificar_cuenta()["id"], "123")
        api.pedir.return_value = {"user_id": "456", "username": "otra"}
        with self.assertRaises(ValueError):
            api.verificar_cuenta()

    def test_facebook_conserva_verificacion_anterior(self):
        api = app.MetaAPI("123", "prueba", "v26.0", "facebook")
        api.pedir = Mock(return_value={"id": "123", "username": "citywin"})
        self.assertEqual(api.verificar_cuenta()["id"], "123")
        api.pedir.assert_called_once_with("GET", "123", params={"fields": "id,username"})

    def test_error_no_expone_token(self):
        api = app.MetaAPI("123", "TOKEN_PRIVADO", "v26.0")
        api.http = Mock()
        api.http.request.return_value.ok = False
        api.http.request.return_value.status_code = 400
        api.http.request.return_value.json.return_value = {"error": {"code": 190, "message": "Token inválido TOKEN_PRIVADO"}}
        with self.assertRaises(RuntimeError) as error:
            api.crear("https://example.test/imagen.jpg")
        self.assertNotIn("TOKEN_PRIVADO", str(error.exception))
        self.assertIn("[OCULTO]", str(error.exception))
        self.assertEqual(api.http.request.call_count, 1)

    def test_transporte_post_sin_reintentos(self):
        api = app.MetaAPI("123", "TOKEN_PRIVADO", "v26.0")
        api.http = Mock()
        api.http.request.side_effect = requests.Timeout("TOKEN_PRIVADO")
        with self.assertRaises(RuntimeError) as error:
            api.publicar("contenedor")
        self.assertNotIn("TOKEN_PRIVADO", str(error.exception))
        self.assertEqual(api.http.request.call_count, 1)

    def test_publica_stories_con_parametros_correctos(self):
        api = app.MetaAPI("123", "TOKEN_PRIVADO", "v26.0")
        api.pedir = Mock(return_value={"id": "456"})
        self.assertEqual(api.crear("https://example.test/imagen.jpg"), "456")
        api.pedir.assert_called_with("POST", "123/media", data={"media_type": "STORIES", "image_url": "https://example.test/imagen.jpg"})
        api.publicar("456")
        api.pedir.assert_called_with("POST", "123/media_publish", data={"creation_id": "456"})


class CatalogoTests(unittest.TestCase):
    def test_error_en_carpeta_vacia(self):
        with tempfile.TemporaryDirectory() as carpeta:
            with self.assertRaisesRegex(ValueError, "Faltan días"):
                generar_catalogo.generar(Path(carpeta), "prueba", "raiz")


if __name__ == "__main__":
    unittest.main()
