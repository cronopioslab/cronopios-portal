"""Qué pestañas del portal del cliente tienen algo que mostrar (así no aparecen vacías),
y las piezas pendientes que muestra el panel «Pendientes» (solo lectura)."""

from .models import Indicador, MetricaDiaria

PENDIENTES_MAX = 8


def _miniatura(post):
    for pm in post.media_attachments.all():
        a = pm.media_asset
        if a.media_type == "image" and a.file:
            return a.file.url
        if a.thumbnail:
            return a.thumbnail.url
    return ""


def _pendientes(ws_id):
    from apps.composer.models import Post

    qs = (
        Post.objects.for_workspace(ws_id)
        .filter(platform_posts__status="pending_client")
        .distinct()
        .prefetch_related("media_attachments__media_asset")
        .order_by("scheduled_at", "-created_at")
    )
    posts = list(qs[:PENDIENTES_MAX])
    total = qs.count() if len(posts) == PENDIENTES_MAX else len(posts)
    return [
        {"id": p.id, "titulo": (p.title or p.caption or "Pieza")[:60], "thumb": _miniatura(p)} for p in posts
    ], total


def pestanas_portal(request):
    sesion = getattr(request, "session", None)
    if not sesion or not sesion.get("is_portal_session"):
        return {}
    ws_id = sesion.get("portal_workspace_id")
    if not ws_id:
        return {}
    pendientes, total = _pendientes(ws_id)
    return {
        "portal_tiene_reportes": Indicador.objects.filter(workspace_id=ws_id, visible_cliente=True).exists(),
        "portal_tiene_metricas": MetricaDiaria.objects.filter(workspace_id=ws_id).exists(),
        "portal_pendientes": pendientes,
        "portal_pendientes_total": total,
    }
