"""Plataforma interna con la paleta Cronopios: oscuro por defecto, barra lateral a la izquierda con la marca en texto,
botón luna/sol, colores fijos llevados a las variables del tema y contraste legible en los dos temas."""

import re
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import Client

from apps.client_portal.test_cronopios import CronopiosPortalBase
from apps.client_portal.test_paleta import _contraste

RAIZ = Path(settings.BASE_DIR)
CSS = RAIZ / "static" / "css" / "cronopios-plataforma.css"
PAGINAS = RAIZ / "static" / "css" / "cronopios-plataforma-paginas.css"


def _tokens(tema):
    css = CSS.read_text()
    bloque = css.split(f'html[data-tema="{tema}"] {{')[1].split("\n}")[0]
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", bloque)}


class BaseDeLaPlataformaTests(CronopiosPortalBase):
    def entrar(self):
        navegador = Client()
        navegador.force_login(self.owner)
        return navegador

    def _pagina(self):
        respuesta = self.entrar().get("/metricas/")
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.content.decode()

    def test_oscuro_por_defecto_y_las_hojas_van_en_orden(self):
        html = self._pagina()
        self.assertIn('data-tema="oscuro"', html)
        self.assertIn('class="cr-app', html)
        orden = [html.index(f"css/{n}.css") for n in ("cronopios-2026", "cronopios-rediseno", "cronopios-paleta", "cronopios-plataforma", "cronopios-plataforma-paginas")]
        self.assertEqual(orden, sorted(orden))
        self.assertIn("localStorage.getItem('cr-tema')", html)

    def test_la_marca_es_texto_sin_fondo_arriba_de_la_barra_lateral_con_el_boton_luna_sol(self):
        html = self._pagina()
        self.assertIn('class="cr-wordmark"', html)
        self.assertNotIn("brightbean-studio-logo", html)
        self.assertNotIn("cronopios-logo", html)
        marca, boton, selector = html.index('class="cr-side-brand"'), html.index('id="cr-tema"'), html.index("Workspace switcher")
        self.assertLess(marca, boton)
        self.assertLess(boton, selector)
        self.assertEqual(html.count('id="cr-tema"'), 1)
        self.assertEqual(len(re.findall(r"<button[^>]*data-cr-tema", html)), 2)  # barra lateral y barra superior del celular
        self.assertIn("body.cr-app .sidebar-review-banner { display:none !important; }", CSS.read_text())
        self.assertNotIn("Get started", html)

    def test_la_barra_lateral_tiene_sus_etiquetas_en_espanol(self):
        html = self._pagina()
        for texto in ("Publicar", "Crear idea", "Bandeja social", "Notificaciones", "Semáforo", "Métricas"):
            self.assertIn(f'<span class="sidebar-nav-label">{texto}</span>', html)

    def test_el_acceso_usa_la_marca_en_texto_y_no_el_robot(self):
        html = Client().get("/accounts/login/").content.decode()
        self.assertIn('class="cr-wordmark"', html)
        self.assertNotIn("cronopios-weebo", html)
        self.assertNotIn("#0E7C5A", html.split("</style>")[-1] if "</style>" in html else html)


class TemasDeLaPlataformaTests(CronopiosPortalBase):
    VARIABLES = ["--surface-page", "--surface-0", "--surface-1", "--surface-2", "--border", "--text-primary", "--text-secondary", "--text-tertiary",
                 "--text-inverse", "--primary", "--primary-soft", "--success-500", "--warning-500", "--error-500", "--info-500", "--neutral-50", "--neutral-900"]

    def test_los_dos_temas_definen_todas_las_variables(self):
        for tema in ("oscuro", "claro"):
            v = _tokens(tema)
            for nombre in self.VARIABLES:
                self.assertIn(nombre, v, f"{tema} {nombre}")

    def test_el_claro_sigue_siendo_blanco_opaco_sin_crema(self):
        v = _tokens("claro")
        self.assertEqual(v["--surface-page"], "#F4F4F1")
        self.assertEqual(v["--surface-0"], "#FBFBF9")

    def test_contraste_de_texto_en_los_dos_temas(self):
        for tema in ("oscuro", "claro"):
            v = _tokens(tema)
            for fondo in ("--surface-0", "--surface-1", "--surface-page"):
                for texto in ("--text-primary", "--text-secondary", "--text-tertiary", "--primary"):
                    self.assertGreaterEqual(_contraste(v[texto], v[fondo]), 4.5, f"{tema} {texto} sobre {fondo}")
            for estado in ("--success-700", "--warning-700", "--error-700", "--info-700"):
                self.assertGreaterEqual(_contraste(v[estado], v["--surface-0"]), 4.5, f"{tema} {estado}")

    def test_el_boton_principal_se_lee_en_los_dos_temas(self):
        self.assertGreaterEqual(_contraste("#070B16", _tokens("oscuro")["--primary"]), 4.5)
        self.assertGreaterEqual(_contraste("#070B16", "#5C9FC5"), 4.5)
        self.assertGreaterEqual(_contraste(_tokens("claro")["--text-inverse"], _tokens("claro")["--primary"]), 4.5)

    def test_no_queda_naranja_de_brightbean_en_las_hojas(self):
        for archivo in (CSS, PAGINAS):
            # Los selectores [style*="..."] solo reconocen el color viejo en la plantilla; lo que se aplica es la variable.
            texto = re.sub(r'\[style\*="[^"]*"\]', "", archivo.read_text()).upper()
            for naranja in ("#F97316", "#EA580C", "#FB923C", "#FDBA74", "#FFEDD5", "#FFF7ED", "#C2410C"):
                self.assertNotIn(naranja, texto, archivo.name)


class CssGeneradoTests(CronopiosPortalBase):
    def test_el_css_de_las_paginas_internas_esta_al_dia_con_las_plantillas(self):
        resultado = subprocess.run([sys.executable, str(RAIZ / "branding" / "generar_css_plataforma.py"), "--check"], capture_output=True)
        self.assertEqual(
            resultado.returncode,
            0,
            "Corre `python3 branding/generar_css_plataforma.py` y sube el archivo generado.",
        )

    def test_el_calendario_y_las_ideas_usan_las_variables_del_tema(self):
        css = PAGINAS.read_text()
        self.assertIn("body.cr-app .cal-day { ", css)
        self.assertIn("background:var(--surface-0)", css.split("body.cr-app .cal-day { ")[1].split("}")[0])
        self.assertIn("body.cr-app .idea-card", css)
