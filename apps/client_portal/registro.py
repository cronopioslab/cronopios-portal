"""Cronopios: the record of what the portal published by itself, for the API.

One dict per piece (``None`` when the portal never tried to publish it): what was
published, on which account, when it really went out, its type, the link or id of
the real post, whether it failed and who approved it. Read through
``GET /api/v1/posts/{id}`` so Claude can copy it into the vault and the client log.
"""

from django.core.exceptions import ObjectDoesNotExist

from apps.client_portal.linkedin import aprobada_por_cliente, ultima_accion_de_aprobacion


def _iso(value):
    return value.isoformat().replace("+00:00", "Z") if value else None


def _aprobacion(pp) -> dict:
    ultima = ultima_accion_de_aprobacion(pp)
    if ultima is None or not aprobada_por_cliente(pp):
        return {"aprobada_por": None, "aprobada_at": None}
    return {
        "aprobada_por": ultima.user.display_name if ultima.user_id else None,
        "aprobada_at": _iso(ultima.created_at),
    }


def registro_de_publicacion(pp):
    try:
        meta = pp.publicacion_meta
    except ObjectDoesNotExist:
        meta = None
    if meta is not None:
        return {
            "red": pp.social_account.platform,
            "estado": meta.estado,
            "formato": meta.formato,
            "cuenta": meta.cuenta,
            "publicada_at": _iso(meta.publicada_at),
            "enlace": meta.post_url,
            "id_en_la_red": meta.post_id,
            "items": meta.items or [],
            "error": meta.error,
            "resultado_incierto": meta.resultado_incierto,
            **_aprobacion(pp),
        }
    try:
        li = pp.publicacion_linkedin
    except ObjectDoesNotExist:
        return None
    from apps.client_portal.models import ConexionLinkedIn

    conexion = ConexionLinkedIn.objects.filter(workspace_id=pp.post.workspace_id).first()
    return {
        "red": "linkedin",
        "estado": li.estado,
        "formato": "post",
        "cuenta": conexion.organizacion_urn if conexion else "",
        "publicada_at": _iso(li.updated_at) if li.estado == "publicada" else None,
        "enlace": li.post_url,
        "id_en_la_red": li.post_urn,
        "items": [],
        "error": li.error,
        "resultado_incierto": li.resultado_incierto,
        **_aprobacion(pp),
    }
