"""Cronopios: datos del tablero «Métricas» (tarjetas KPI, canales, embudo, páginas, experimentos).

Todo sale de ``MetricaDiaria`` de UN cliente (nunca mezcla clientes) con las mismas
reglas del semáforo y del resumen: períodos de igual largo, el último día respeta el
rezago de la fuente, cobertura mínima, y **sin dato nunca es 0**: se muestra «sin
datos todavía». Los gráficos son SVG generados aquí, sin librerías externas.

El semáforo de cada KPI NO se reinventa: sale del ``Indicador`` del cliente que mide
esa misma métrica (ver ``indicadores_estandar``). Si no hay indicador, el KPI es gris
(«no configurado»), nunca verde ni rojo.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from urllib.parse import urlparse

from . import resumen, servicios
from .conector import GA4, GSC, fin_de_fuente
from .models import ConexionMetricas, ConfigSemaforo, Experimento, Indicador
from .resumen import _cobertura_ok, _dimensiones, _pct, _serie, _ventanas

PERIODOS = (7, 28, 90)
PERIODO_INICIAL = 28
VB_W, VB_H = 100, 30  # caja del mini gráfico

# (fuente, clave, etiqueta, tipo, formato, mejor, clave del mini gráfico, numerador, denominador)
KPIS = [
    (GA4, "sessions", "Sesiones", "suma", "entero", "sube", "sessions", None, None),
    (GA4, "users", "Usuarios por día", "promedio", "entero", "sube", "users", None, None),
    (
        GA4,
        "engagement_rate",
        "Interacción",
        "ratio",
        "porcentaje",
        "sube",
        "engagement_rate",
        "engaged_sessions",
        "sessions",
    ),
    (GA4, "key_events", "Acciones clave en el sitio", "suma", "entero", "sube", "key_events", None, None),
    (GSC, "clicks", "Clics en Google", "suma", "entero", "sube", "clicks", None, None),
    (GSC, "impressions", "Impresiones en Google", "suma", "entero", "sube", "impressions", None, None),
    (GSC, "ctr", "CTR", "ratio", "porcentaje", "sube", "ctr", "clicks", "impressions"),
    (GSC, "position", "Posición promedio", "posicion", "posicion", "baja", "position", None, None),
]

# Verdes de la marca y neutros de la web: sin azules ni violetas. Cada canal también va con su nombre y su %.
# Variables de CSS (static/css/cronopios-2026.css): cada tema define sus seis tonos, para que las barras se vean en claro y en oscuro.
PALETA_CANALES = [f"var(--cr-canal-{n})" for n in range(1, 7)]


def periodo_valido(texto) -> int:
    try:
        n = int(texto)
    except (TypeError, ValueError):
        return PERIODO_INICIAL
    return n if n in PERIODOS else PERIODO_INICIAL


# ---------------------------------------------------------------------------
# Formato
# ---------------------------------------------------------------------------


def _entero(valor: float | None) -> str:
    """Conteos (sesiones, clics, eventos): siempre enteros, con punto de miles."""
    return "—" if valor is None else f"{round(valor):,}".replace(",", ".")


def _cambio(cambio: float | None) -> str:
    if cambio is None:
        return ""
    return "0%" if abs(cambio) < 0.5 else f"{cambio:+.0f}%"


def _formatear(valor: float | None, formato: str) -> str:
    if valor is None:
        return "—"
    if formato == "porcentaje":
        return f"{valor * 100:.1f}%".replace(".", ",")
    if formato == "entero":
        return _entero(valor)
    return servicios.fmt(valor)


def _tendencia_texto(estado: str, cambio: float | None, formato: str) -> str:
    """Texto neutro: sin alarmas ni rojos."""
    if estado == "reuniendo":
        return "Estamos reuniendo datos"
    if estado == "sin_datos" or cambio is None:
        return "Sin datos todavía"
    if abs(cambio) < 1:
        return "Se mantiene estable"
    if formato == "posicion":
        return "Mejoró su posición promedio" if cambio < 0 else "Quedó algo más abajo en promedio"
    return f"{'Subió' if cambio > 0 else 'Bajó'} {abs(cambio):.0f}% frente al período anterior"


# ---------------------------------------------------------------------------
# Mini gráficos y anillo (SVG propio)
# ---------------------------------------------------------------------------


def trazo_tendencia(valores: list[float | None]) -> str:
    """Atributo ``d`` de un <path> en una caja 100x30. Los días sin dato cortan la línea
    (no se dibujan como 0)."""
    reales = [v for v in valores if v is not None]
    if len(reales) < 2:
        return ""
    lo, hi = min(reales), max(reales)
    n = len(valores)
    partes: list[str] = []
    en_linea = False
    for i, v in enumerate(valores):
        if v is None:
            en_linea = False
            continue
        x = i / (n - 1) * VB_W if n > 1 else 0
        y = VB_H / 2 if hi == lo else (VB_H - 3) - (v - lo) / (hi - lo) * (VB_H - 6)
        partes.append(f"{'L' if en_linea else 'M'}{x:.1f} {y:.1f}")
        en_linea = True
    return " ".join(partes)


def segmentos_anillo(partes: list[tuple[str, float]]) -> list[dict]:
    """Segmentos de un anillo de circunferencia 100 (r = 15.9155). ``partes`` = (nombre, valor)."""
    total = sum(v for _, v in partes if v and v > 0)
    if not total:
        return []
    acumulado = 0.0
    salida = []
    for i, (nombre, valor) in enumerate(partes):
        if not valor or valor <= 0:
            continue
        pct = valor / total * 100
        salida.append(
            {
                "nombre": nombre,
                "pct": pct,
                "pct_texto": f"{pct:.0f}%",
                "largo": f"{max(pct - 0.6, 0.1):.2f}",  # un huequito entre segmentos
                "resto": f"{100 - max(pct - 0.6, 0.1):.2f}",
                "desfase": f"{25 - acumulado:.2f}",
                "color": PALETA_CANALES[i % len(PALETA_CANALES)],
            }
        )
        acumulado += pct
    return salida


# ---------------------------------------------------------------------------
# Cálculo por ventana
# ---------------------------------------------------------------------------


def _agregar(ws, fuente, tipo, clave, num, den, desde, hasta, n, dimension="") -> tuple[float | None, int]:
    """Valor del período y días con dato. ``None`` si no alcanza la cobertura."""
    if tipo in ("suma", "promedio"):
        serie = _serie(ws, fuente, clave, dimension, desde, hasta)
        if not _cobertura_ok(len(serie), n):
            return None, len(serie)
        if tipo == "suma":
            return resumen._suma(serie, n), len(serie)
        return sum(serie.values()) / len(serie), len(serie)
    if tipo == "ratio":
        a, b = _serie(ws, fuente, num, "", desde, hasta), _serie(ws, fuente, den, "", desde, hasta)
        dias = a.keys() & b.keys()
        if not _cobertura_ok(len(dias), n):
            return None, len(dias)
        total = sum(b[d] for d in dias)
        return (sum(a[d] for d in dias) / total if total else None), len(dias)
    # posición: promedio ponderado por impresiones
    pos, imp = _serie(ws, fuente, "position", "", desde, hasta), _serie(ws, fuente, "impressions", "", desde, hasta)
    dias = pos.keys() & imp.keys()
    if not _cobertura_ok(len(dias), n):
        return None, len(dias)
    total = sum(imp[d] for d in dias)
    return (sum(pos[d] * imp[d] for d in dias) / total if total else None), len(dias)


@dataclass
class Kpi:
    fuente: str
    clave: str
    etiqueta: str
    formato: str
    mejor: str
    valor: float | None = None
    anterior: float | None = None
    cambio_pct: float | None = None
    estado: str = "sin_datos"  # ok | reuniendo | sin_datos
    trazo: str = ""
    color: str = servicios.GRIS  # solo vista interna (o cliente con semáforo completo)
    razon: str = ""
    mensaje_cliente: str = ""

    @property
    def valor_texto(self) -> str:
        return _formatear(self.valor, self.formato) if self.estado == "ok" else "—"

    @property
    def tendencia(self) -> str:
        return _tendencia_texto(self.estado, self.cambio_pct, self.formato)

    @property
    def cambio_texto(self) -> str:
        if self.estado != "ok" or self.cambio_pct is None:
            return ""
        return _cambio(self.cambio_pct)

    @property
    def sentido(self) -> str:
        """mejora | baja | estable | nada — para colorear la flecha sin alarmar."""
        if self.estado != "ok" or self.cambio_pct is None:
            return "nada"
        if abs(self.cambio_pct) < 1:
            return "estable"
        sube = self.cambio_pct > 0
        return "mejora" if sube == (self.mejor == "sube") else "baja"

    @property
    def flecha(self) -> str:
        if self.sentido == "nada":
            return "·"
        if self.sentido == "estable":
            return "→"
        return "↗" if self.cambio_pct > 0 else "↘"


@dataclass
class Canal:
    nombre: str
    valor: float | None
    pct: float = 0.0
    pct_texto: str = ""
    cambio_pct: float | None = None
    color: str = ""

    @property
    def valor_texto(self) -> str:
        return _entero(self.valor)

    @property
    def cambio_texto(self) -> str:
        return _cambio(self.cambio_pct)


@dataclass
class Etapa:
    nombre: str
    valor: float | None
    ancho: float = 0.0  # % del ancho de la primera etapa
    paso_texto: str = ""  # «de la etapa anterior»
    es_evento: bool = False

    @property
    def valor_texto(self) -> str:
        return _entero(self.valor) if self.valor is not None else "sin datos todavía"


@dataclass
class Pagina:
    url: str
    clics: float
    cambio_pct: float | None

    @property
    def ruta(self) -> str:
        """Solo la ruta (el dominio es el mismo sitio): cabe en el celular. La URL completa va en el title."""
        return urlparse(self.url).path or "/"

    @property
    def clics_texto(self) -> str:
        return _entero(self.clics)

    @property
    def cambio_texto(self) -> str:
        return _cambio(self.cambio_pct)


@dataclass
class ExperimentoVista:
    titulo: str
    indicador: str
    dias: int
    color: str
    cambio_texto: str
    prevista: dt.date | None


@dataclass
class Panel:
    dias: int
    hoy: dt.date
    conexion: ConexionMetricas | None = None
    kpis_ga4: list[Kpi] = field(default_factory=list)
    kpis_gsc: list[Kpi] = field(default_factory=list)
    canales: list[Canal] = field(default_factory=list)
    anillo: list[dict] = field(default_factory=list)
    anillo_total: str = ""
    embudo: list[Etapa] = field(default_factory=list)
    paginas: list[Pagina] = field(default_factory=list)
    experimentos: list[ExperimentoVista] = field(default_factory=list)
    ga4_lista: bool = False
    gsc_lista: bool = False
    hay_datos: bool = False
    muestra_color: bool = False  # interno, o cliente con el semáforo completo prendido
    periodo_texto: str = ""

    @property
    def kpis(self) -> list[Kpi]:
        return [*self.kpis_ga4, *self.kpis_gsc]


# ---------------------------------------------------------------------------
# Armado
# ---------------------------------------------------------------------------


def _clave_indicador(ind: Indicador) -> str | None:
    if ind.fuente not in (GA4, GSC) or not ind.metrica or "@" in ind.metrica:
        return None
    return f"{ind.fuente}:{ind.metrica}"


def _kpi(ws, spec, fin: dt.date, n: int, evaluaciones: dict) -> Kpi:
    fuente, clave, etiqueta, tipo, formato, mejor, clave_grafico, num, den = spec
    k = Kpi(fuente=fuente, clave=clave, etiqueta=etiqueta, formato=formato, mejor=mejor)
    (a0, a1), (p0, p1) = _ventanas(fin, n)
    actual, dias_a = _agregar(ws, fuente, tipo, clave, num, den, a0, a1, n)
    previo, dias_p = _agregar(ws, fuente, tipo, clave, num, den, p0, p1, n)
    if dias_a == 0 and dias_p == 0:
        k.estado = "sin_datos"
    elif actual is None or previo is None:
        k.estado = "reuniendo"
    else:
        k.valor, k.anterior, k.cambio_pct, k.estado = actual, previo, _pct(actual, previo), "ok"

    serie = _serie(ws, fuente, clave_grafico, "", a0, a1)
    dias = [a0 + dt.timedelta(days=i) for i in range(n)]
    k.trazo = trazo_tendencia([serie.get(d) for d in dias])

    ev = evaluaciones.get(f"{fuente}:{clave}")
    if ev is None:
        k.color, k.razon = servicios.GRIS, "Sin indicador configurado: todavía no se evalúa."
    else:
        k.color, k.razon = ev.color, ev.razon
        k.mensaje_cliente = servicios.vista_cliente(ev, completo=False)["mensaje"]
    return k


def _canales(ws, fin: dt.date, n: int) -> tuple[list[Canal], list[dict], str]:
    (a0, a1), (p0, p1) = _ventanas(fin, n)
    canales: list[Canal] = []
    for nombre in _dimensiones(ws, GA4, "channel_sessions", a0, a1):
        act, _ = _agregar(ws, GA4, "suma", "channel_sessions", None, None, a0, a1, n, nombre)
        if act is None:
            continue
        previo, _ = _agregar(ws, GA4, "suma", "channel_sessions", None, None, p0, p1, n, nombre)
        canales.append(Canal(nombre=nombre, valor=act, cambio_pct=_pct(act, previo) if previo else None))
    canales.sort(key=lambda c: -(c.valor or 0))
    canales = canales[:6]
    total = sum(c.valor for c in canales) or 0
    anillo = segmentos_anillo([(c.nombre, c.valor) for c in canales])
    for i, c in enumerate(canales):
        c.pct = (c.valor / total * 100) if total else 0
        c.pct_texto = f"{c.pct:.0f}%"
        c.color = PALETA_CANALES[i % len(PALETA_CANALES)]
    return canales, anillo, _entero(total) if total else ""


def _embudo(ws, con: ConexionMetricas, fin: dt.date, n: int) -> list[Etapa]:
    """sesiones → cada evento clave configurado, en el orden en que se configuraron."""
    (a0, a1), _ = _ventanas(fin, n)
    # El embudo mira solo el período actual: no depende de que exista el período anterior.
    sesiones, _ = _agregar(ws, GA4, "suma", "sessions", None, None, a0, a1, n)
    etapas = [Etapa(nombre="Sesiones", valor=sesiones)]
    for evento in con.eventos_clave:
        valor, _ = _agregar(ws, GA4, "suma", "key_event", None, None, a0, a1, n, evento)
        etapas.append(Etapa(nombre=evento, valor=valor, es_evento=True))
    base = etapas[0].valor
    anterior = None
    for e in etapas:
        if e.valor is not None and base:
            e.ancho = max(min(e.valor / base * 100, 100), 3)
        if e.valor is not None and anterior:
            e.paso_texto = f"{e.valor / anterior * 100:.1f}% de la etapa anterior".replace(".", ",")
        anterior = e.valor if e.valor is not None else None
    return etapas


def _paginas(ws, fin: dt.date, n: int) -> list[Pagina]:
    (a0, a1), (p0, p1) = _ventanas(fin, n)
    filas = []
    for url in _dimensiones(ws, GSC, "page_clicks", a0, a1):
        act, _ = _agregar(ws, GSC, "suma", "page_clicks", None, None, a0, a1, n, url)
        if act is None:
            continue
        previo, _ = _agregar(ws, GSC, "suma", "page_clicks", None, None, p0, p1, n, url)
        filas.append(Pagina(url=url, clics=act, cambio_pct=_pct(act, previo) if previo else None))
    return sorted(filas, key=lambda p: -p.clics)[:8]


def _experimentos(ws, hoy: dt.date, por_indicador: dict) -> list[ExperimentoVista]:
    salida = []
    for exp in Experimento.objects.filter(indicador__workspace=ws, estado=Experimento.Estado.ACTIVO).select_related(
        "indicador"
    ):
        ev = por_indicador.get(exp.indicador_id)
        cambio = getattr(ev, "cambio_exp_pct", None) if ev else None
        if cambio is None and ev is not None:
            cambio = ev.cambio_base_pct
        salida.append(
            ExperimentoVista(
                titulo=exp.titulo,
                indicador=exp.indicador.nombre,
                dias=max((hoy - exp.fecha_inicio).days, 0),
                color=ev.color if ev else servicios.GRIS,
                cambio_texto="" if cambio is None else f"{_cambio(cambio)} vs. la línea del experimento",
                prevista=exp.fecha_fin_prevista,
            )
        )
    return sorted(salida, key=lambda e: -e.dias)


def construir_panel(ws, dias: int = PERIODO_INICIAL, hoy: dt.date | None = None, *, interno: bool) -> Panel:
    dias = dias if dias in PERIODOS else PERIODO_INICIAL
    hoy = hoy or servicios.hoy_del_cliente(ws)
    panel = Panel(dias=dias, hoy=hoy, periodo_texto=f"Últimos {dias} días frente a los {dias} anteriores")
    con = ConexionMetricas.objects.filter(workspace=ws).first()
    panel.conexion = con
    if con is None:
        return panel
    cfg = ConfigSemaforo.objects.filter(workspace=ws).first()
    panel.muestra_color = interno or bool(cfg and cfg.semaforo_completo_al_cliente)

    todas = servicios.evaluar_workspace(ws, hoy)
    por_clave = {k: e for e in todas if (k := _clave_indicador(e.indicador))}
    por_indicador = {e.indicador.id: e for e in todas}

    panel.ga4_lista, panel.gsc_lista = con.ga4_lista, con.gsc_lista
    for spec in KPIS:
        fuente = spec[0]
        if not interno and spec[1] == "key_events":
            continue  # las acciones clave son de uso interno: ventas y contactos se miden en el CRM
        if (fuente == GA4 and not con.ga4_lista) or (fuente == GSC and not con.gsc_lista):
            continue
        k = _kpi(ws, spec, fin_de_fuente(con, fuente, hoy), dias, por_clave)
        (panel.kpis_ga4 if fuente == GA4 else panel.kpis_gsc).append(k)

    if con.ga4_lista:
        fin = fin_de_fuente(con, GA4, hoy)
        panel.canales, panel.anillo, panel.anillo_total = _canales(ws, fin, dias)
        panel.embudo = _embudo(ws, con, fin, dias)
    if con.gsc_lista and interno:
        panel.paginas = _paginas(ws, fin_de_fuente(con, GSC, hoy), dias)
    panel.experimentos = _experimentos(ws, hoy, por_indicador)
    panel.hay_datos = any(k.estado == "ok" for k in panel.kpis)
    return panel
