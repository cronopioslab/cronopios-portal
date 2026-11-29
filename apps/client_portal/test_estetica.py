"""Estética Cronopios 2026: la paleta, las fuentes locales y las formas del semáforo no se pierden."""

import datetime as dt
import re
from pathlib import Path

from django.conf import settings
from django.test import Client
from django.utils import timezone

from apps.client_portal.models import MagicLinkToken
from apps.client_portal.test_cronopios import CronopiosPortalBase
from apps.indicadores.models import ConexionMetricas, MetricaDiaria

CSS = Path(settings.BASE_DIR) / "static" / "css" / "cronopios-2026.css"
PLANTILLAS = Path(settings.BASE_DIR) / "templates"
PALETA = ["#030A14", "#08131F", "#0A1A2B", "#132235", "#1D3A40", "#2BFF88", "#E6F0F8", "#8DA5BA", "#58728A"]
PAGINAS = [
    "/portal/",
    "/portal/approvals/",
    "/portal/published/",
    "/portal/activity/",
    "/portal/reports/",
    "/portal/metrics/",
]


class EsteticaTests(CronopiosPortalBase):
    def entrar(self):
        token = MagicLinkToken.objects.create(user=self.client_user, workspace=self.workspace)
        navegador = Client()
        navegador.post(f"/portal/{token.token}/")
        return navegador

    def test_la_hoja_de_estilos_usa_la_paleta_de_la_web(self):
        css = CSS.read_text().lower()
        for color in PALETA:
            self.assertIn(color.lower(), css, color)

    def test_las_fuentes_estan_en_el_proyecto_y_no_se_piden_a_un_servicio_externo(self):
        css = CSS.read_text()
        archivos = re.findall(r"url\('\.\./fonts/([^']+)'\)", css)
        self.assertGreaterEqual(len(archivos), 7)
        for nombre in archivos:
            self.assertTrue((Path(settings.BASE_DIR) / "static" / "fonts" / nombre).is_file(), nombre)
        self.assertNotIn("http", css)
        self.assertNotIn("googleapis", css)
        for familia in ("Outfit", "JetBrains Mono", "Instrument Serif"):
            self.assertIn(f"font-family:'{familia}'", css)

    def test_titulares_outfit_800_mayusculas_y_datos_en_mono(self):
        css = CSS.read_text()
        self.assertRegex(css, r"body\.cr26 h1 \{[^}]*font-weight:800; text-transform:uppercase")
        self.assertRegex(css, r"\.cr-num \{[^}]*var\(--cr-mono\)")
        self.assertRegex(css, r"\.cr-serif \{[^}]*var\(--cr-serif\)")

    def test_todas_las_pantallas_del_cliente_cargan_la_estetica(self):
        navegador = self.entrar()
        for ruta in PAGINAS:
            r = navegador.get(ruta)
            self.assertEqual(r.status_code, 200, ruta)
            html = r.content.decode()
            self.assertIn('class="cr26', html, ruta)
            self.assertIn("css/cronopios-2026.css", html, ruta)
            self.assertNotIn("fonts.googleapis", html, ruta)

    def test_pantallas_de_acceso_y_enlace_vencido(self):
        token = MagicLinkToken.objects.create(user=self.client_user, workspace=self.workspace)
        for url in (f"/portal/{token.token}/", "/portal/expired/"):
            html = Client().get(url).content.decode()
            self.assertIn('class="cr26', html, url)
            self.assertIn("css/cronopios-2026.css", html, url)

    def test_no_quedan_fondos_blancos_ni_grises_sin_cubrir(self):
        """Cada clase clara de Tailwind que usan las pantallas del cliente tiene su versión oscura."""
        css = CSS.read_text()
        usadas = set()
        for ruta in list((PLANTILLAS / "client_portal").glob("*.html")):
            if ruta.name == "reports.html":
                continue
            usadas |= set(
                re.findall(r"\b((?:bg|border|text)-(?:white|stone-\d+|gray-\d+|orange-\d+|black))\b", ruta.read_text())
            )
        for clase in usadas - {"bg-black", "text-stone-800", "text-stone-900"}:
            self.assertIn(f".{clase}", css, clase)
        for clase in ("text-stone-800", "text-stone-900"):
            self.assertIn(f".{clase}", css)
        for ruta in (PLANTILLAS / "client_portal").glob("*.html"):
            texto = ruta.read_text()
            self.assertNotRegex(texto, r"background:\s*#(?:fff|ffffff|f[0-9a-f]{5})\b", ruta.name)

    def test_los_botones_de_decision_no_dependen_solo_del_color(self):
        html = (PLANTILLAS / "client_portal" / "_client_card.html").read_text()
        for texto in ("Aprobar", "Pedir cambios", "Rechazar", "Pausar"):
            self.assertIn(texto, html)
        for forma in ("sem-forma amarillo", "sem-forma gris", "sem-forma verde"):
            self.assertIn(forma, html)

    def test_sin_azul_cielo_ni_violeta_en_los_graficos(self):
        from apps.indicadores import panel

        fuentes = [
            (PLANTILLAS / "indicadores" / "_panel.html").read_text(),
            (PLANTILLAS / "indicadores" / "_kpi.html").read_text(),
            CSS.read_text(),
            " ".join(panel.PALETA_CANALES),
        ]
        for texto in fuentes:
            for prohibido in ("#38bdf8", "56,189,248", "#818cf8", "#a78bfa", "#7c3aed", "#3b82f6"):
                self.assertNotIn(prohibido, texto.lower(), prohibido)

    def test_las_formas_del_semaforo_estan_definidas(self):
        css = CSS.read_text()
        self.assertRegex(css, r"\.sem-forma\.rojo \{ clip-path:polygon\(50% 0,100% 100%,0 100%\)")
        self.assertRegex(css, r"\.sem-forma\.amarillo \{ clip-path:polygon\(50% 0,100% 50%")
        self.assertIn(".sem-forma.verde { border-radius:50%; }", css)
        self.assertRegex(css, r"\.sem-forma\.gris \{[^}]*background:transparent")
        estilos = (PLANTILLAS / "indicadores" / "_estilos.html").read_text()
        self.assertIn("clip-path:polygon(50% 0,100% 100%,0 100%)", estilos)

    def test_el_tablero_muestra_el_semaforo_con_forma_y_texto(self):
        from apps.indicadores.conector import sincronizar_indicadores
        from apps.indicadores.models import Indicador

        hoy = timezone.localdate()
        ConexionMetricas.objects.create(
            workspace=self.workspace,
            activo=True,
            ga4_cuenta_id="ca_1",
            ga4_propiedad="1",
            gsc_cuenta_id="ca_2",
            gsc_sitio="sc-domain:x.test",
        )
        for i in range(56):
            MetricaDiaria.objects.create(
                workspace=self.workspace,
                fuente="ga4",
                metrica="sessions",
                fecha=hoy - dt.timedelta(days=1 + i),
                valor=40 if i < 28 else 100,
            )
        Indicador.objects.create(
            workspace=self.workspace, nombre="Sesiones", fuente="ga4", metrica="sessions", configurado=True
        )
        sincronizar_indicadores(self.workspace, "ga4", hoy - dt.timedelta(days=80), hoy)
        from django.template.loader import render_to_string

        from apps.indicadores import panel as panel_mod

        p = panel_mod.construir_panel(self.workspace, 28, hoy, interno=True)
        html = render_to_string(
            "indicadores/_panel.html",
            {"panel": p, "periodos": panel_mod.PERIODOS, "interno": True, "workspace": self.workspace},
        )
        self.assertIn('<span class="bbd-sem rojo"><i class="sem-forma rojo"></i>Rojo</span>', html)
        self.assertIn('<span class="bbd-sem gris"><i class="sem-forma gris"></i>Gris</span>', html)
        # los experimentos activos también llevan forma + texto
        from apps.indicadores.models import Experimento

        Experimento.objects.create(
            indicador=Indicador.objects.get(workspace=self.workspace),
            titulo="Prueba",
            fecha_inicio=hoy - dt.timedelta(days=3),
        )
        p = panel_mod.construir_panel(self.workspace, 28, hoy, interno=True)
        html = render_to_string(
            "indicadores/_panel.html",
            {"panel": p, "periodos": panel_mod.PERIODOS, "interno": True, "workspace": self.workspace},
        )
        self.assertRegex(
            html,
            r'<span class="bbd-sem (rojo|amarillo)"><i class="sem-forma (rojo|amarillo)"></i>(Rojo|Amarillo)</span></div>\s*<div class="bbd-exp-s">',
        )

    def test_ancho_de_escritorio_y_una_columna_en_celular(self):
        css = CSS.read_text()
        self.assertIn("body.cr26 .max-w-5xl { max-width:1100px; }", css)
        html = (PLANTILLAS / "indicadores" / "_panel.html").read_text()
        self.assertRegex(html, r"@media \(max-width:560px\).*\.bbd-kpis \{ grid-template-columns:1fr;")
        self.assertIn("minmax(240px,1fr)", html)
        self.assertIn("max-width:1100px", (PLANTILLAS / "indicadores" / "metricas.html").read_text())
