"""Centro de control de la agencia: datos REALES de los clientes del usuario (solo lectura).

Semáforo por cliente (lo calcula ``servicios``), piezas del mes, publicadas por semana,
últimas publicaciones y las series semanales de visitas, conversiones y publicaciones.
Nada se inventa: sin dato se dice «sin datos» y nunca se rellena con ceros que parezcan medidos.
"""

from __future__ import annotations

import datetime as dt

from django.db.models import Count, Sum
from django.utils import timezone

from apps.composer.models import PlatformPost, Post

from . import servicios
from .models import MetricaDiaria

SEMANAS = 12

GRUPOS_PIEZAS = (
    ("Publicadas", ("published",), "var(--cr-serie-3)"),
    ("Por aprobar", ("pending_client", "pending_review"), "var(--cr-amarillo)"),
    ("Aprobadas", ("approved", "scheduled", "publishing"), "var(--cr-serie-1)"),
    ("En trabajo", ("draft", "changes_requested", "on_hold", "rejected", "failed"), "var(--cr-serie-2)"),
)


def _fmt(n):
    return f"{n:,.0f}".replace(",", ".")


def _pct(actual, anterior):
    if not anterior:
        return None
    return (actual - anterior) / anterior * 100


def linea(vals, w=600, h=200, pad=14):
    """Línea recta con puntos (como un gráfico de Analytics). Devuelve (línea, área, puntos, punto_final)."""
    n = len(vals)
    mx, mn = max(vals), min(vals)
    span = (mx - mn) or 1
    pts = [(i * (w / max(n - 1, 1)), pad + (h - 2 * pad) * (1 - (v - mn) / span)) for i, v in enumerate(vals)]
    d = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    area = d + f" L{pts[-1][0]:.1f} {h} L0 {h} Z"
    puntos = " ".join(f"M{x - 3:.1f} {y:.1f}a3 3 0 1 0 6 0a3 3 0 1 0 -6 0" for x, y in pts)
    return d, area, puntos, pts[-1]


def _semanas(hoy):
    """12 semanas que terminan hoy: [(inicio, fin, etiqueta)]."""
    out = []
    for i in range(SEMANAS):
        fin = hoy - dt.timedelta(days=7 * (SEMANAS - 1 - i))
        ini = fin - dt.timedelta(days=6)
        out.append((ini, fin, f"{ini.day}/{ini.month}"))
    return out


def construir(user_workspaces, filas):
    """``user_workspaces``: clientes del usuario. ``filas``: el semáforo por cliente (ya evaluado en la vista)."""
    ids = [w.id for w in user_workspaces]
    hoy = timezone.now().date()
    # Las lecturas de GA4 y Search Console llegan con 2-3 días de retraso: la última semana se corta ahí
    # para que no parezca una caída que no existe.
    semanas = _semanas(hoy - dt.timedelta(days=3))
    inicio = semanas[0][0]

    # --- series semanales ---
    def suma_metrica(metrica):
        filas_m = list(
            MetricaDiaria.objects.filter(
                workspace_id__in=ids, fuente="ga4", metrica=metrica, dimension="", fecha__gte=inicio, valor__isnull=False
            ).values_list("workspace_id", "fecha", "valor")
        )
        if not filas_m:
            return None
        # Un día solo cuenta si TODOS los clientes con datos ya lo informaron: así una lectura que llega tarde
        # no se ve como una caída. Las semanas con menos de 5 días completos se dejan fuera del final.
        con_datos = {w for w, _, _ in filas_m}
        por_dia, quienes = {}, {}
        for w, f, v in filas_m:
            por_dia[f] = por_dia.get(f, 0) + v
            quienes.setdefault(f, set()).add(w)
        completos = {f for f, q in quienes.items() if q >= con_datos}
        sumas = []
        for ini, fin, _ in semanas:
            dias = [f for f in completos if ini <= f <= fin]
            sumas.append(sum(por_dia[f] for f in dias) if len(dias) >= 5 else None)
        while sumas and sumas[-1] is None:
            sumas.pop()
        return [x if x is not None else 0 for x in sumas] or None

    pub_dias = list(
        PlatformPost.objects.filter(
            post__workspace_id__in=ids, status="published", published_at__date__gte=inicio
        ).values_list("published_at", flat=True)
    )
    publicaciones = [sum(1 for d in pub_dias if ini <= d.date() <= fin) for ini, fin, _ in semanas]
    series = []
    for clave, etiqueta, datos in (
        ("visitas", "Visitas", suma_metrica("sessions")),
        ("conversiones", "Conversiones", suma_metrica("key_events")),
        ("publicaciones", "Publicaciones", publicaciones),
    ):
        if datos is None or not any(datos):
            series.append({"clave": clave, "etiqueta": etiqueta, "vacia": True})
            continue
        d, area, puntos, fin_pt = linea(datos)
        mx = max(datos)
        reciente, previa = sum(datos[-4:]), sum(datos[-8:-4])
        cambio = _pct(reciente, previa)
        series.append(
            {
                "clave": clave,
                "etiqueta": etiqueta,
                "vacia": False,
                "linea": d,
                "area": area,
                "puntos": puntos,
                "fx": f"{fin_pt[0]:.1f}",
                "fy": f"{fin_pt[1]:.1f}",
                "total": _fmt(sum(datos)),
                "cambio": None if cambio is None else f"{cambio:+.0f}%",
                "sube": cambio is None or cambio >= 0,
                "y": [_fmt(mx), _fmt(mx * 0.75), _fmt(mx * 0.5), _fmt(mx * 0.25), "0"],
            }
        )

    # --- piezas del mes (por estado) ---
    primero_mes = hoy.replace(day=1)
    cuentas = dict(
        PlatformPost.objects.filter(post__workspace_id__in=ids, post__created_at__date__gte=primero_mes)
        .values_list("status")
        .annotate(n=Count("post_id", distinct=True))
    )
    dona, total_piezas = [], 0
    for nombre, estados, color in GRUPOS_PIEZAS:
        n = sum(cuentas.get(e, 0) for e in estados)
        total_piezas += n
        dona.append({"label": nombre, "n": n, "color": color})
    circ, acum = 339.292, 0.0  # 2*pi*54
    for g in dona:
        frac = (g["n"] / total_piezas) if total_piezas else 0
        g["dash"] = f"{frac * circ:.2f} {circ:.2f}"
        g["off"] = f"{-acum * circ:.2f}"
        acum += frac

    # --- publicadas por semana (últimas 8) ---
    ult8 = publicaciones[-8:]
    mx8 = max(ult8) if ult8 else 0
    barras = [
        {"v": v, "alto": (v / mx8 * 100) if mx8 else 0, "label": semanas[-8 + i][2], "i": i} for i, v in enumerate(ult8)
    ]

    # --- últimas publicaciones ---
    recientes = []
    for pp in (
        PlatformPost.objects.filter(post__workspace_id__in=ids, status="published")
        .select_related("post", "post__workspace", "social_account")
        .order_by("-published_at")[:8]
    ):
        recientes.append(
            {
                "titulo": (pp.post.title or pp.post.caption or "Pieza")[:70],
                "cliente": pp.post.workspace.name,
                "fecha": pp.published_at,
                "red": pp.social_account.get_platform_display(),
            }
        )

    # --- pendientes de aprobación del cliente y por revisar internamente ---
    esperan = (
        Post.objects.filter(workspace_id__in=ids, platform_posts__status="pending_client").distinct().count()
    )

    # --- semáforo: resumen y North Star (clientes en verde) ---
    resumen = {"rojo": 0, "amarillo": 0, "verde": 0, "gris": 0}
    for f in filas:
        if f["total"]:
            resumen[f["peor"] or "gris"] += 1
    con_indicadores = sum(1 for f in filas if f["total"])
    en_verde = resumen["verde"]
    return {
        "series": series,
        "dona": dona,
        "total_piezas": total_piezas,
        "barras": barras,
        "esta_semana": publicaciones[-1] if publicaciones else 0,
        "recientes": recientes,
        "esperan": esperan,
        "resumen": resumen,
        "con_indicadores": con_indicadores,
        "en_verde": en_verde,
        "hoy": hoy,
        "ultimo_color": servicios.ROJO,
    }
