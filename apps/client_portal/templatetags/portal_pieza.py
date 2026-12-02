from django import template

from apps.client_portal import presentacion

register = template.Library()


@register.simple_tag
def preparar_pieza(post):
    """Calcula red y mockup de la pieza si la vista todavía no lo hizo (la tarjeta se puede renderizar suelta)."""
    if not hasattr(post, "mock_tipo"):
        presentacion.anotar(post)
    return ""
