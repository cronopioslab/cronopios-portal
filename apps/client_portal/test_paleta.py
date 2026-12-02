"""Paleta Cronopios: una sola fuente de colores, bienvenida fija, degradados sin imágenes, Aprobar en verde y sin naranja."""

import json
import re
from pathlib import Path

from django.conf import settings
from django.test import Client

from apps.client_portal.models import MagicLinkToken
from apps.client_portal.test_cronopios import CronopiosPortalBase

RAIZ = Path(settings.BASE_DIR)
CSS = RAIZ / "static" / "css" / "cronopios-paleta.css"
REDISENO = RAIZ / "static" / "css" / "cronopios-rediseno.css"
PALETA = json.loads((RAIZ / "branding" / "paleta-cronopios.json").read_text())


def _luminancia(h):
    h = h.lstrip("#")
    c = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contraste(a, b):
    la, lb = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class ArchivosDeLaPaletaTests(CronopiosPortalBase):
    def test_la_copia_para_piezas_y_web_es_identica_a_la_del_portal(self):
        self.assertEqual(CSS.read_text(), (RAIZ / "branding" / "paleta-cronopios.css").read_text())

    def test_todos_los_tonos_de_las_familias_estan_en_el_css_y_en_el_md(self):
        css = CSS.read_text().upper()
        md = (RAIZ / "branding" / "paleta-cronopios.md").read_text().upper()
        for familia in PALETA["familias"].values():
            for tono in familia:
                self.assertIn(tono["hex"].upper(), css, tono["nombre"])
                self.assertIn(tono["hex"].upper(), md, tono["nombre"])

    def test_el_contraste_de_todos_los_pares_de_texto_se_lee(self):
        for par in PALETA["contraste"]:
            self.assertGreaterEqual(_contraste(par["primer_plano"], par["fondo"]), 4.5, par["par"])

    def test_el_claro_sigue_siendo_blanco_opaco_sin_crema_ni_durazno(self):
        claro = CSS.read_text().split('html[data-tema="claro"]')[1]
        self.assertIn("#F4F4F1", claro)
        for tono_calido in ("255,196,160", "#F2F1EC", "#F4F0EA"):
            self.assertNotIn(tono_calido, claro)

    def test_no_hay_naranja_en_la_paleta_ni_en_el_rediseno(self):
        for archivo in (CSS, REDISENO):
            texto = archivo.read_text().upper()
            for naranja in ("#F97316", "#EA580C", "#FB923C", "#FDBA74", "#FFEDD5", "#FFF7ED"):
                self.assertNotIn(naranja, texto, archivo.name)

    def test_los_degradados_de_las_piezas_son_los_aprobados(self):
        css = re.sub(r"\s+", "", CSS.read_text())
        for g in PALETA["degradados"]:
            if g["nombre"] in ("violeta", "azul", "verde", "bienvenida", "boton", "banner"):
                self.assertIn(re.sub(r"\s+", "", g["css"]), css, g["nombre"])


class AplicacionTests(CronopiosPortalBase):
    def entrar(self):
        token = MagicLinkToken.objects.create(user=self.client_user, workspace=self.workspace)
        navegador = Client()
        navegador.post(f"/portal/{token.token}/")
        return navegador

    def test_la_bienvenida_es_un_degradado_fijo_que_no_depende_de_imagenes(self):
        html = self.entrar().get("/portal/").content.decode()
        self.assertIn('class="cr-hero', html)
        self.assertNotIn("cr-heroimg", html)
        css = REDISENO.read_text()
        self.assertIn("background:var(--cr-grad-bienvenida)", css.split(".cr-hero {")[1].split("}")[0])

    def test_sin_piezas_la_franja_y_la_bienvenida_se_ven_igual_con_degradados(self):
        html = self.entrar().get("/portal/").content.decode()
        self.assertIn("cr-strip", html)
        self.assertEqual(html.count("cr-gcard deco"), 4)
        self.assertIn("var(--cr-grad-violeta)", html)
        self.assertIn("var(--cr-grad-azul)", html)
        self.assertIn("var(--cr-grad-verde)", html)

    def test_las_hojas_de_la_paleta_se_cargan_despues_del_rediseno(self):
        html = self.entrar().get("/portal/").content.decode()
        self.assertLess(html.index("cronopios-rediseno.css"), html.index("cronopios-paleta.css"))

    def test_aprobar_es_verde_y_los_demas_botones_son_violeta_o_azul(self):
        plantilla = (RAIZ / "templates" / "client_portal" / "_client_card.html").read_text()
        self.assertIn('class="cr-btn aprobar">Aprobar</button>', plantilla)
        css = REDISENO.read_text()
        self.assertIn(".cr-btn.aprobar { background:var(--cr-ok);", css)
        self.assertIn(".cr-btn.fill { background:var(--cr-boton-bg);", css)
