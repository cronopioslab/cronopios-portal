"""El sitio público no debe cargar nada de Google, Meta ni LinkedIn antes del consentimiento.

Solo `sitio/consentimiento.js` puede nombrar esos servicios, y sus scripts se crean únicamente
después de que el visitante acepta su categoría. Las páginas no pueden traer etiquetas propias.
"""

import re
from pathlib import Path

SITIO = Path(__file__).resolve().parent.parent / "sitio"
PAGINAS = [SITIO / "index.html", SITIO / "privacidad.html"]
TERCEROS = re.compile(
    r"googletagmanager|google-analytics|gtag\(|fbq\(|connect\.facebook|facebook\.net|snap\.licdn|"
    r"_linkedin_partner_id|fonts\.googleapis|fonts\.gstatic|doubleclick|cdnjs|cloudflare",
    re.I,
)


def test_las_paginas_no_traen_etiquetas_de_terceros():
    for pagina in PAGINAS:
        assert not TERCEROS.search(pagina.read_text(encoding="utf-8")), pagina.name


def test_las_paginas_cargan_el_aviso_y_enlazan_privacidad():
    for pagina in PAGINAS:
        html = pagina.read_text(encoding="utf-8")
        assert '<script src="/consentimiento.js"></script>' in html, pagina.name
        assert 'href="/privacidad"' in html, pagina.name
        assert "data-cr-cookies" in html, pagina.name


def test_cada_servicio_se_carga_solo_dentro_de_su_funcion_de_consentimiento():
    js = (SITIO / "consentimiento.js").read_text(encoding="utf-8")
    # Los tres ID y los tres servicios, y el marcador impide cargar mientras no haya ID real.
    for marcador in ("G-XXXXXXXXXX", "PIXEL_META_XXXX", "PARTNER_ID_XXXX"):
        assert marcador in js
    assert "!/X{4}/.test(id)" in js
    # Nada se ejecuta al cargar el archivo: solo desde aplicar(), que depende de la decisión.
    assert "if (d.analisis) cargarGA4();" in js
    assert "if (d.publicidad) { cargarMeta(); cargarLinkedIn(); }" in js
    for llamada in ("cargarGA4()", "cargarMeta()", "cargarLinkedIn()"):
        fuera = [m for m in re.finditer(re.escape(llamada), js)]
        assert len(fuera) == 2, llamada  # la definición y la única llamada en aplicar()


def test_las_fuentes_estan_en_el_sitio():
    css = (SITIO / "fuentes.css").read_text(encoding="utf-8")
    for archivo in re.findall(r"url\('/fonts/([^']+)'\)", css):
        assert (SITIO / "fonts" / archivo).is_file(), archivo


def test_las_librerias_estan_en_el_sitio():
    html = (SITIO / "index.html").read_text(encoding="utf-8")
    for src in re.findall(r'<script src="([^"]+)"', html):
        assert src.startswith("/"), src  # ninguna librería viene de un servidor externo
        assert (SITIO / src.lstrip("/")).is_file(), src
    assert (SITIO / "vendor" / "LICENSE-GSAP.txt").is_file()
