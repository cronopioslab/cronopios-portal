#!/usr/bin/env python3
"""Genera static/css/cronopios-plataforma-paginas.css: lleva a la paleta Cronopios los colores fijos
(grises «stone», naranja de BrightBean y tonos de estado) que las pantallas internas escriben en sus bloques <style>
y en sus atributos style="...". No cambia ninguna plantilla: agrega reglas más específicas (body.cr-app ...) que usan
las variables del tema (oscuro o claro), así cada pantalla sigue la apariencia elegida.

Uso:  python3 branding/generar_css_plataforma.py          # reescribe el archivo
      python3 branding/generar_css_plataforma.py --check  # falla si el archivo no está al día (lo usa un test)
Cuando una plantilla cambie sus colores fijos, se vuelve a correr este script.
"""

import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLAS = RAIZ / "templates"
SALIDA = RAIZ / "static" / "css" / "cronopios-plataforma-paginas.css"
# El portal del cliente y los correos tienen su propio diseño; no se tocan.
EXCLUIR = ("client_portal/", "/email/", "indicadores/agencia.html")

SUELO = lambda t: f"var({t})"  # noqa: E731

FONDO = {
    "FFFFFF": "--surface-0", "FAFAF9": "--surface-1", "F5F5F4": "--surface-2", "EEEEEC": "--surface-3", "F0EFED": "--surface-3",
    "E7E5E4": "--border", "D6D3D1": "--border-hover", "A8A29E": "--text-ghost", "78716C": "--text-tertiary",
    "FFF7ED": "--primary-soft", "FFEDD5": "--primary-muted", "FED7AA": "--brand-300",
    "F97316": "--cr-boton-bg", "EA580C": "--cr-boton-bg", "FB923C": "--cr-boton-bg", "0E7C5A": "--cr-boton-bg", "0B6449": "--cr-boton-bg",
    "EFF6FF": "--info-50", "DBEAFE": "--info-50", "3B82F6": "--info-500",
    "F0FDF4": "--success-50", "DCFCE7": "--success-50", "22C55E": "--success-500", "16A34A": "--success-500",
    "F0FDFA": "--accent-teal-soft", "CCFBF1": "--accent-teal-soft", "14B8A6": "--accent-teal",
    "FEF2F2": "--error-50", "FEE2E2": "--error-50", "EF4444": "--error-500", "DC2626": "--error-500",
    "EEF2FF": "--accent-indigo-soft", "E0E7FF": "--accent-indigo-soft", "6366F1": "--accent-indigo",
    "F5F3FF": "--accent-indigo-soft", "EDE9FE": "--accent-indigo-soft", "7C3AED": "--accent-indigo",
    "FEFCE8": "--warning-50", "FEF3C7": "--warning-50", "FFFBEB": "--warning-50", "EAB308": "--warning-500", "F59E0B": "--warning-500",
}
TEXTO = {
    "1C1917": "--text-primary", "292524": "--text-primary", "0C0A09": "--text-primary", "111111": "--text-primary",
    "44403C": "--text-secondary", "57534E": "--text-secondary",
    "78716C": "--text-tertiary", "A8A29E": "--text-ghost", "D6D3D1": "--text-ghost",
    "C2410C": "--brand-700", "9A3412": "--brand-700", "EA580C": "--brand-600", "F97316": "--brand-600", "FB923C": "--brand-600",
    "1D4ED8": "--info-700", "2563EB": "--info-700", "3B82F6": "--info-500",
    "15803D": "--success-700", "166534": "--success-700", "16A34A": "--success-700", "22C55E": "--success-500",
    "B91C1C": "--error-700", "991B1B": "--error-700", "DC2626": "--error-500", "EF4444": "--error-500",
    "4338CA": "--accent-indigo", "6D28D9": "--accent-indigo", "7C3AED": "--accent-indigo",
    "A16207": "--warning-700", "92400E": "--warning-700", "B45309": "--warning-700", "CA8A04": "--warning-700",
    "0F766E": "--accent-teal", "0D9488": "--accent-teal",
}
BORDE = {
    "E7E5E4": "--border", "E5E5E5": "--border", "EEEEEC": "--border", "F5F5F4": "--border", "FFFFFF": "--surface-0",
    "D6D3D1": "--border-hover", "A8A29E": "--border-hover",
    "FED7AA": "--brand-300", "FDBA74": "--brand-300", "F97316": "--primary", "EA580C": "--primary",
    "BFDBFE": "COLOR:--info-500", "BBF7D0": "COLOR:--success-500", "FECACA": "COLOR:--error-500", "C7D2FE": "COLOR:--accent-indigo",
    "FEF08A": "COLOR:--warning-500", "99F6E4": "COLOR:--accent-teal", "DDD6FE": "COLOR:--accent-indigo",
}
HEX = re.compile(r"#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})\b|\bwhite\b", re.I)


def _norm(h):
    h = h.upper()
    return "".join(c * 2 for c in h) if len(h) == 3 else h


def _sustituye(valor, tabla):
    """Cambia cada color conocido del valor por su variable. Devuelve (nuevo, cuántos)."""
    cambios = 0

    def cambia(m):
        nonlocal cambios
        h = "FFFFFF" if m.group(0).lower() == "white" else _norm(m.group(1))
        t = tabla.get(h)
        if not t:
            return m.group(0)
        cambios += 1
        if t.startswith("COLOR:"):
            return f"color-mix(in srgb,var({t[6:]}) 35%,var(--border))"
        return f"var({t})"

    return HEX.sub(cambia, valor), cambios


def _tabla(prop):
    p = prop.strip().lower()
    if p in ("background", "background-color"):
        return FONDO
    if p in ("color", "fill", "stroke", "caret-color"):
        return TEXTO
    if p.startswith("border") or p.startswith("outline"):
        return BORDE
    return None


def _declaraciones(cuerpo):
    out, sobre_boton = [], False
    decls = [d for d in re.split(r";(?![^()]*\))", cuerpo) if ":" in d]
    for d in decls:
        prop, _, valor = d.partition(":")
        prop, valor = prop.strip(), valor.strip()
        imp = " !important" if valor.lower().endswith("!important") else ""
        valor = re.sub(r"\s*!important$", "", valor, flags=re.I)
        if "url(" in valor or "gradient" in valor or "{{" in valor or "{%" in valor or not _tabla(prop):
            continue
        nuevo, n = _sustituye(valor, _tabla(prop))
        if n:
            out.append((prop, nuevo, imp))
            if prop.lower().startswith("background") and "--cr-boton-bg" in nuevo:
                sobre_boton = True
    if sobre_boton:  # texto blanco sobre el fondo naranja -> el texto del botón violeta
        for i, (p, v, imp) in enumerate(out):
            if p.lower() == "color":
                out[i] = (p, v, imp)
        if not any(p.lower() == "color" for p, _, _ in out):
            out.append(("color", "var(--cr-boton-txt)", ""))
        else:
            out = [(p, "var(--cr-boton-txt)" if p.lower() == "color" and "surface-0" in v else v, imp) for p, v, imp in out]
    return out


def _reglas(css, prefijo="body.cr-app "):
    """Recorre el CSS de un bloque <style> y devuelve las reglas con colores sustituidos."""
    resultado, i, n = [], 0, len(css)
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    n = len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        prelude = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        cuerpo = css[j + 1 : k - 1]
        i = k
        if "{{" in prelude or "{%" in prelude or "{%" in cuerpo[:40]:
            continue
        if prelude.startswith("@media") or prelude.startswith("@supports"):
            interior = _reglas(cuerpo, prefijo)
            if interior:
                resultado.append(f"{prelude} {{\n" + "\n".join("  " + r for r in interior) + "\n}")
            continue
        if prelude.startswith("@") or not prelude:
            continue
        decls = _declaraciones(cuerpo)
        if not decls:
            continue
        sels = ", ".join(prefijo + s.strip() for s in prelude.split(",") if s.strip() and not s.strip().startswith("@"))
        resultado.append(f"{sels} {{ " + " ".join(f"{p}:{v}{imp};" for p, v, imp in decls) + " }")
    return resultado


ATRIBUTO = re.compile(r'style="([^"]*)"')
DECL_INLINE = re.compile(r"(background(?:-color)?|color|border(?:-[a-z]+)?)\s*:\s*([^;\"]+)", re.I)


def _inline(texto):
    """Reglas para colores fijos escritos en style="..." (solo fondos y bordes; el texto blanco sobre color se respeta)."""
    vistos, reglas = set(), []
    for m in ATRIBUTO.finditer(texto):
        for d in DECL_INLINE.finditer(m.group(1)):
            prop, valor = d.group(1).lower(), d.group(2).strip()
            if "{{" in valor or "{%" in valor or prop == "color" or "url(" in valor or "gradient" in valor:
                continue
            tabla = _tabla(prop)
            if not tabla:
                continue
            nuevo, n = _sustituye(valor, tabla)
            if not n:
                continue
            for esc in sorted({d.group(0).strip(), f"{d.group(1)}: {valor}", f"{d.group(1)}:{valor}"}):
                if esc in vistos or '"' in esc:
                    continue
                vistos.add(esc)
                extra = " color:var(--cr-boton-txt) !important;" if "--cr-boton-bg" in nuevo else ""
                reglas.append(f'body.cr-app [style*="{esc}"] {{ {d.group(1)}:{nuevo} !important;{extra} }}')
    return reglas


def generar():
    estilos, inline = [], []
    for f in sorted(PLANTILLAS.rglob("*.html")):
        rel = f.relative_to(PLANTILLAS).as_posix()
        if any(x in "/" + rel for x in EXCLUIR):
            continue
        txt = f.read_text(encoding="utf-8")
        for b in re.findall(r"<style[^>]*>(.*?)</style>", txt, flags=re.S | re.I):
            estilos.extend(_reglas(b))
        inline.extend(_inline(txt))
    unicas = list(dict.fromkeys(estilos))
    inline = list(dict.fromkeys(inline))
    cabecera = (
        "/* GENERADO por branding/generar_css_plataforma.py: no editar a mano.\n"
        "   Lleva a la paleta Cronopios los colores fijos de las pantallas internas (bloques <style> y atributos style).\n"
        "   Cada regla usa las variables del tema (oscuro o claro). */\n"
    )
    return cabecera + "\n".join(unicas) + "\n\n/* Colores escritos directamente en los atributos style */\n" + "\n".join(inline) + "\n"


if __name__ == "__main__":
    nuevo = generar()
    if "--check" in sys.argv:
        sys.exit(0 if SALIDA.exists() and SALIDA.read_text(encoding="utf-8") == nuevo else 1)
    SALIDA.write_text(nuevo, encoding="utf-8")
    print(f"{SALIDA.relative_to(RAIZ)}: {nuevo.count(chr(10))} líneas")
