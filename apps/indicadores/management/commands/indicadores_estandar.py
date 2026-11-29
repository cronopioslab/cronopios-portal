"""Cronopios: crea los indicadores estándar del tablero «Métricas» para un cliente.

    python manage.py indicadores_estandar --espacio "Cliente"

Un indicador por KPI (sesiones, usuarios, interacción, conversiones, clics, impresiones, CTR, posición),
leído de GA4 / Search Console con los umbrales de siempre (amarillo 10 %, rojo 25 %).
Es lo que da semáforo a las tarjetas: sin indicador, la tarjeta queda en gris «no configurado».
Idempotente: no toca los indicadores que ya existen (ni sus umbrales).
"""

from django.core.management.base import BaseCommand

from apps.indicadores.models import Indicador
from apps.indicadores.util import resolver_espacio

ESTANDAR = [
    ("Sesiones del sitio", "ga4", "sessions", "sube", "suma"),
    ("Usuarios por día", "ga4", "users", "sube", "promedio"),
    ("Interacción de las visitas", "ga4", "engagement_rate", "sube", "promedio"),
    ("Conversiones (eventos clave)", "ga4", "key_events", "sube", "suma"),
    ("Clics en Google", "search_console", "clicks", "sube", "suma"),
    ("Impresiones en Google", "search_console", "impressions", "sube", "suma"),
    ("CTR en Google", "search_console", "ctr", "sube", "promedio"),
    ("Posición promedio en Google", "search_console", "position", "baja", "promedio"),
]


class Command(BaseCommand):
    help = "Crea los indicadores estándar (uno por KPI del tablero) para un cliente."

    def add_arguments(self, p):
        p.add_argument("--espacio", required=True)

    def handle(self, *args, **o):
        ws = resolver_espacio(o["espacio"])
        for nombre, fuente, metrica, sentido, agregacion in ESTANDAR:
            _, nuevo = Indicador.objects.get_or_create(
                workspace=ws,
                fuente=fuente,
                metrica=metrica,
                defaults={
                    "nombre": nombre,
                    "sentido_bueno": sentido,
                    "agregacion": agregacion,
                    "configurado": True,
                },
            )
            self.stdout.write(f"{'Creado' if nuevo else 'Ya existía'}: {nombre}")
