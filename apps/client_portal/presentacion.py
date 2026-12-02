"""Datos de PRESENTACIÓN de una pieza para el portal (red, mockup, imagen). Solo lectura: no cambia estados ni aprobaciones."""

REDES = {
    "instagram": ("Instagram", "ig"),
    "linkedin_personal": ("LinkedIn", "li"),
    "linkedin_company": ("LinkedIn", "li"),
    "facebook": ("Facebook", "fb"),
    "devto": ("Blog", "blog"),
}


def primera_red(post):
    """(nombre, clave) de la primera red de la pieza; si es desconocida, el nombre que da el programa."""
    for pp in post.platform_posts.all():
        plat = pp.social_account.platform
        if plat in REDES:
            return REDES[plat]
        return (pp.social_account.get_platform_display(), "otra")
    return ("Pieza", "otra")


def _medios(post):
    return [pm.media_asset for pm in post.media_attachments.all() if pm.media_asset and pm.media_asset.file]


def imagen_de(post):
    for a in _medios(post):
        if a.media_type == "image":
            return a.file.url
        if getattr(a, "thumbnail", None):
            return a.thumbnail.url
    return ""


def anotar(post):
    """Agrega a la pieza: red_nombre, red_clave, mock_tipo (feed|li|hist|blog), mock_imagen, mock_video, mock_poster."""
    post.red_nombre, post.red_clave = primera_red(post)
    medios = _medios(post)
    video = next((a for a in medios if a.media_type == "video"), None)
    post.mock_imagen = imagen_de(post)
    post.mock_video = video.file.url if video else ""
    post.mock_poster = video.thumbnail.url if video is not None and getattr(video, "thumbnail", None) else ""
    if post.red_clave == "blog":
        post.mock_tipo = "blog"
    elif post.red_clave == "li":
        post.mock_tipo = "li"
    elif video is not None:
        post.mock_tipo = "hist"
    else:
        post.mock_tipo = "feed"
    return post
