"""Tema oscuro (por defecto, el original de Cronopios) o claro (opción) en el portal del cliente: botón luna/sol junto a «Salir»,
elección recordada en el navegador, blanco opaco sin tono crema y contraste legible."""

import re
from pathlib import Path

from django.conf import settings
from django.test import Client

from apps.client_portal.models import MagicLinkToken
from apps.client_portal.test_cronopios import CronopiosPortalBase

CSS = Path(settings.BASE_DIR) / "static" / "css" / "cronopios-2026.css"
PLANTILLAS = Path(settings.BASE_DIR) / "templates"
PAGINAS = ["/portal/", "/portal/approvals/", "/portal/calendar/", "/portal/published/", "/portal/activity/", "/portal/reports/", "/portal/metrics/"]


def _bloque(css, selector):
    m = re.search(re.escape(selector) + r"\s*\{(.*?)\n\}", css, re.S)
    assert m, selector
    return m.group(1)


def _variables(bloque):
    return dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", bloque))


def _luminancia(hex_):
    h = hex_.lstrip("#")
    canales = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canales]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contraste(a, b):
    la, lb = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class TemaTests(CronopiosPortalBase):
    def entrar(self):
        token = MagicLinkToken.objects.create(user=self.client_user, workspace=self.workspace)
        navegador = Client()
        navegador.post(f"/portal/{token.token}/")
        return navegador

    def test_oscuro_por_defecto_en_todas_las_pantallas(self):
        navegador = self.entrar()
        for ruta in PAGINAS:
            html = navegador.get(ruta).content.decode()
            self.assertIn('<html lang="es" data-tema="oscuro">', html, ruta)

    def test_pantallas_de_acceso_y_enlace_vencido_tambien_siguen_el_tema(self):
        token = MagicLinkToken.objects.create(user=self.client_user, workspace=self.workspace)
        for url in (f"/portal/{token.token}/", "/portal/expired/"):
            html = Client().get(url).content.decode()
            self.assertIn('data-tema="oscuro"', html, url)
            self.assertIn("localStorage.getItem('cr-tema')", html, url)

    def test_el_boton_luna_sol_esta_junto_a_salir_y_tiene_nombre_accesible(self):
        html = self.entrar().get("/portal/").content.decode()
        self.assertEqual(html.count('id="cr-tema"'), 1)
        boton = html.index('id="cr-tema"')
        salir = html.index('aria-label="Salir"')
        self.assertLess(boton, salir)
        self.assertLess(salir - boton, 1400)  # inmediatamente antes, sin otros elementos de por medio
        self.assertIn('aria-label="Cambiar a apariencia clara"', html)
        self.assertIn("cr-ico-luna", html)
        self.assertIn("cr-ico-sol", html)

    def test_la_eleccion_se_lee_antes_de_pintar_y_se_guarda_en_el_navegador(self):
        html = self.entrar().get("/portal/").content.decode()
        # lectura en <head>, antes de <body>: la página no parpadea al recargar
        lectura = html.index("localStorage.getItem('cr-tema')")
        self.assertLess(lectura, html.index("<body"))
        self.assertIn("localStorage.setItem('cr-tema'", html)
        # solo se aceptan los dos valores conocidos
        self.assertIn("t==='oscuro'||t==='claro'", html)

    def test_el_script_del_tema_usa_el_nonce_de_la_politica_de_contenido(self):
        plantilla = (PLANTILLAS / "client_portal" / "_tema_head.html").read_text()
        self.assertIn('nonce="{{ request.csp_nonce }}"', plantilla)

    def test_el_tema_claro_es_blanco_opaco_sin_tono_crema(self):
        v = _variables(_bloque(CSS.read_text(), 'html[data-tema="claro"]'))
        self.assertEqual(v["--cr-bg"].upper(), "#F4F4F1")
        self.assertEqual(v["--cr-panel"].upper(), "#FBFBF9")
        for nombre in ("--cr-bg", "--cr-panel", "--cr-panel-2", "--cr-screen"):
            self.assertNotIn("rgba", v[nombre])  # opaco, sin transparencias

    def test_el_tema_oscuro_conserva_la_estetica_2026(self):
        v = _variables(_bloque(CSS.read_text(), ":root"))
        self.assertEqual(v["--cr-bg"].upper(), "#030A14")
        self.assertEqual(v["--cr-green"].upper(), "#2BFF88")

    def test_contraste_legible_en_el_tema_claro(self):
        css = CSS.read_text()
        v = _variables(_bloque(css, 'html[data-tema="claro"]'))
        for fondo in ("--cr-bg", "--cr-panel", "--cr-panel-2"):
            for texto, minimo in (
                ("--cr-text", 7),
                ("--cr-text-2", 7),
                ("--cr-dim", 4.5),
                ("--cr-faint", 4.5),
                ("--cr-green", 4.5),
                ("--cr-rojo", 4.5),
                ("--cr-amarillo", 4.5),
                ("--cr-verde", 4.5),
                ("--cr-gris", 4.5),
            ):
                c = _contraste(v[texto].strip(), v[fondo].strip())
                self.assertGreaterEqual(c, minimo, f"{texto} sobre {fondo}: {c:.2f}")
        # texto de los botones rellenos: color del fondo sobre el verde de marca
        self.assertGreaterEqual(_contraste(v["--cr-bg"].strip(), v["--cr-green"].strip()), 4.5)

    def test_el_semaforo_sigue_distinguiendose_por_forma_y_texto_en_ambos_temas(self):
        css = CSS.read_text()
        for forma in ("sem-forma.rojo", "sem-forma.amarillo", "sem-forma.verde", "sem-forma.gris"):
            self.assertIn(forma, css)

    def test_los_estilos_del_tablero_no_fijan_colores_que_solo_sirven_en_oscuro(self):
        for nombre in ("_panel.html", "_estilos.html"):
            texto = (PLANTILLAS / "indicadores" / nombre).read_text()
            self.assertNotRegex(texto, r"rgba\(\s*(?:255\s*,\s*255\s*,\s*255|43\s*,\s*255\s*,\s*136)", nombre)
            self.assertNotIn("#14B866", texto, nombre)
        base = (PLANTILLAS / "client_portal" / "portal_base.html").read_text()
        self.assertNotIn("#06111F", base)

    def test_los_colores_de_canal_son_variables_definidas_en_ambos_temas_y_se_ven_en_claro(self):
        from apps.indicadores import panel

        css = CSS.read_text()
        claro = _variables(_bloque(css, 'html[data-tema="claro"]'))
        oscuro = _variables(_bloque(css, ":root"))
        self.assertEqual(len(set(panel.PALETA_CANALES)), 6)
        for color in panel.PALETA_CANALES:
            nombre = re.fullmatch(r"var\((--cr-canal-\d)\)", color).group(1)
            self.assertIn(nombre, oscuro, nombre)
            self.assertIn(nombre, claro, nombre)
            # una barra o sector es un gráfico: 3:1 sobre la tarjeta basta (no es texto)
            self.assertGreaterEqual(_contraste(claro[nombre].strip(), claro["--cr-panel"].strip()), 3, nombre)


class RedisenoTests(CronopiosPortalBase):
    """Rediseño: logos sin fondo, robot solo en el botón de contacto, barra en píldora y pantallas nuevas."""

    def entrar(self):
        token = MagicLinkToken.objects.create(user=self.client_user, workspace=self.workspace)
        navegador = Client()
        navegador.post(f"/portal/{token.token}/")
        return navegador

    def test_la_marca_es_texto_sin_fondo_y_el_robot_solo_esta_en_el_boton_de_contacto(self):
        navegador = self.entrar()
        for ruta in PAGINAS:
            html = navegador.get(ruta).content.decode()
            self.assertIn('class="cr-wordmark sm"', html, ruta)
            self.assertNotIn("cronopios-logo", html, ruta)  # el logo con su cuadro negro ya no se usa
            self.assertEqual(html.count("cronopios-weebo"), 1, ruta)  # solo el robot del botón «¿Hablamos?»
            self.assertIn('class="cr-chatorb"', html, ruta)

    def test_logos_de_clientes_sin_recuadro_en_los_dos_temas(self):
        css = (Path(settings.BASE_DIR) / "static" / "css" / "cronopios-rediseno.css").read_text()
        self.assertIn('html[data-tema="oscuro"] .cr-logo-cliente { filter:brightness(0) invert(1); }', css)
        self.assertIn('html[data-tema="claro"] .cr-logo-cliente { filter:brightness(0); }', css)
        self.assertNotIn("background:#", css.split(".cr-logo-cliente {")[1].split("}")[0])

    def test_el_calendario_responde_y_cambia_de_mes(self):
        navegador = self.entrar()
        self.assertEqual(navegador.get("/portal/calendar/").status_code, 200)
        self.assertEqual(navegador.get("/portal/calendar/?mes=2027-02").status_code, 200)
        self.assertEqual(navegador.get("/portal/calendar/?mes=basura").status_code, 200)

    def test_el_calendario_exige_sesion_del_portal(self):
        self.assertNotEqual(Client().get("/portal/calendar/").status_code, 200)
