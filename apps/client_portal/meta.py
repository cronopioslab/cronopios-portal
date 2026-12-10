"""Cronopios: automatic Instagram / Facebook publishing for client-approved pieces.

The publishing itself is NOT reimplemented: BrightBean already ships complete
Facebook and Instagram providers (containers, carousels, multi-photo, status
polling, cleanup). ``PublicadorMeta`` is a thin adapter over them, so the rest of
the code (and the tests) never touch the Graph API. What is new here is only the
safety gate around them: the approval rule (the last approval stands, by the
client or by the team on the client's behalf), the per-client switch, the
single "publishing" mark and the no-retry policy, shared with LinkedIn through
``apps.client_portal.linkedin``.

Scope: Instagram images, carousels of images, REELS and STORIES (one image or
one video per story); Facebook text / link / photos. Facebook video and anything
that does not pass the checks below fall back to the manual flow, with the reason
shown in the 08:00 email. Native story stickers (poll, questions) cannot be set
through the API, so a story whose notes ask for one stays manual.

A piece publishes whether it was loaded on the client's validation channel or
directly on the connected real account of that workspace.
"""

import logging
import re
from dataclasses import dataclass, field

from django.conf import settings

from apps.client_portal.linkedin import medios_de_pieza
from apps.social_accounts.models import SocialAccount

logger = logging.getLogger(__name__)

REDES = ("instagram", "facebook")
NOMBRE_RED = {"instagram": "Instagram", "facebook": "Facebook"}
# Which real (token-holding) accounts may back each network's validation channel.
CUENTAS_REALES = {"instagram": ("instagram", "instagram_login"), "facebook": ("facebook",)}

MB = 1024 * 1024
IG_MAX_TEXTO = 2200
IG_MAX_HASHTAGS = 30
IG_MAX_MENCIONES = 20
IG_MAX_BYTES = 8 * MB
IG_RATIO_MIN, IG_RATIO_MAX = 4 / 5, 1.91
IG_MAX_CARRUSEL = 10  # Meta now documents 20; BrightBean's provider is written for 10
FB_MAX_TEXTO = 63206
FB_MAX_BYTES = 4 * MB
FB_MAX_FOTOS = 10  # providers.facebook.FACEBOOK_MAX_ATTACHED_MEDIA
TIPOS_MANUALES_FB = {"reel", "story", "video", "short"}
EXT_MIME = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}

# Reels / stories. Deliberately on the conservative side of what Meta documents:
# a piece outside these limits goes to the manual flow instead of failing on Meta.
VERTICAL_MIN, VERTICAL_MAX = 0.5, 0.6  # width / height; 9:16 = 0.5625
REEL_MAX_BYTES = 300 * MB
REEL_SEG_MIN, REEL_SEG_MAX = 3, 90
IG_MAX_HISTORIAS = 10  # láminas por grupo de historias en una sola pieza
STORY_VIDEO_MAX_BYTES = 100 * MB
STORY_SEG_MIN, STORY_SEG_MAX = 3, 60
MIMES_VIDEO = {"video/mp4": "MP4", "video/quicktime": "MOV"}
EXT_VIDEO = {"mp4": "video/mp4", "mov": "video/quicktime"}
# Instructions for native stickers live in the piece's internal notes.
STICKER = re.compile(r"sticker|encuesta|caja de preguntas|cuenta regresiva|quiz", re.I)
# "sin stickers" in the notes says the piece has none (the notes may still mention a
# poll that goes in another, manual story).
SIN_STICKER = re.compile(r"\bsin\s+stickers?\b", re.I)


REDES_SOLO_JPG = ("instagram", "facebook", "linkedin_company", "linkedin_personal")  # not the blog (devto)


def imagenes_no_jpg(account, assets) -> str:
    """The clear message to give when a piece for Instagram, Facebook or LinkedIn is
    loaded with an image that is not JPG ("" = fine). Images always go as JPG."""
    if account.platform not in REDES_SOLO_JPG:
        return ""
    malas = [a for a in assets if a.media_type == "image" and _mime(a) != "image/jpeg"]
    if not malas:
        return ""
    nombres = ", ".join(f"«{a.filename}»" for a in malas[:5])
    return (
        f"Las imágenes van siempre en JPG, y {nombres} no lo es (PNG u otro formato). "
        "Expórtala en JPG, súbela otra vez y cárgala en la pieza."
    )


def es_canal_meta_de_validacion(account) -> bool:
    return account.platform in REDES and account.is_validation_placeholder


def red_de(account) -> str:
    """The network ("instagram" / "facebook") of a validation channel or of a real
    account ("instagram_login" is Instagram); "" for anything else."""
    for red, plataformas in CUENTAS_REALES.items():
        if account.platform in plataformas:
            return red
    return ""


def es_canal_meta_publicable(account, conexion) -> bool:
    """The piece is on a channel the automatic publishing serves: the workspace's
    validation channel for that network, or the real account linked to it."""
    if conexion is None:
        return False
    if es_canal_meta_de_validacion(account) and account.platform == conexion.red:
        return "@" not in (account.account_handle or "")
    return conexion.cuenta_real_id is not None and account.id == conexion.cuenta_real_id


def lleva_sticker(pp) -> bool:
    notas = pp.post.internal_notes or ""
    if (pp.platform_extra or {}).get("publicar_sin_sticker") or SIN_STICKER.search(notas):
        return False
    return bool(STICKER.search(notas))


def _mime(asset) -> str:
    if asset.mime_type in ("image/jpeg", "image/png"):
        return asset.mime_type
    return EXT_MIME.get(asset.file_extension, "")


def _problema_de_imagen(asset, red, vertical=False) -> str:
    """Why one image cannot be sent as-is to ``red`` ("" = fine). ``vertical``:
    a story image, which must be 9:16 instead of the feed's 4:5 - 1,91:1."""
    mime = _mime(asset)
    nombre = f"«{asset.filename}»"
    if red == "instagram":
        if mime != "image/jpeg":
            return f"{nombre} no es JPEG (Instagram solo acepta JPEG por la API)"
        if asset.file_size and asset.file_size > IG_MAX_BYTES:
            return f"{nombre} pesa más de 8 MB, el máximo de Instagram"
        if not (asset.width and asset.height):
            return f"no se pudo comprobar la proporción de {nombre}"
        if vertical:
            return _problema_de_vertical(asset)
        ratio = asset.width / asset.height
        if not (IG_RATIO_MIN <= ratio <= IG_RATIO_MAX):
            return f"la proporción de {nombre} no está entre 4:5 y 1,91:1"
    else:
        if not mime:
            return f"{nombre} no es JPG ni PNG"
        if asset.file_size and asset.file_size > FB_MAX_BYTES:
            return f"{nombre} pesa más de 4 MB, el máximo de Facebook"
    return ""


def _mime_video(asset) -> str:
    if asset.mime_type in MIMES_VIDEO:
        return asset.mime_type
    return EXT_VIDEO.get(asset.file_extension, "")


def formato_instagram(pp, medios) -> str:
    """"reel", "story", "carrusel" or "imagen" ("" = nothing to publish).

    The piece says what it is with ``platform_extra["post_type"]`` ("reel" /
    "story"); without it, one video is a reel (Instagram has no feed video) and
    images are a feed image or carousel.
    """
    pista = (pp.platform_extra or {}).get("post_type")
    if pista in ("reel", "story"):
        return pista
    if any(a.media_type == "video" for a in medios):
        return "reel"
    if not medios:
        return ""
    # Vertical 9:16 images cannot go to the feed (4:5 at most): they are stories.
    if all(a.width and a.height and VERTICAL_MIN <= a.width / a.height <= VERTICAL_MAX for a in medios):
        return "story"
    return "carrusel" if len(medios) > 1 else "imagen"


def puntos_pendientes(pp) -> list[str]:
    """Lines of the piece that still carry open questions ("confirmar con...",
    "por definir", "pendiente"): the same stop-words the blog forwarding uses."""
    from apps.client_portal.tasks import PENDING_MARKERS

    # The blog's markers plus the bare word, as the request asks: a false alarm only
    # sends the piece to the manual flow with a warning, never publishes it.
    marcadores = re.compile(PENDING_MARKERS.pattern + r"|\bpendiente\b", re.I)
    post = pp.post
    texto = "\n".join(
        [pp.platform_specific_title or post.title or "", pp.effective_caption or "", post.internal_notes or ""]
    )
    return [ln.strip() for ln in texto.splitlines() if marcadores.search(ln)]


def _problema_de_video(asset, formato) -> str:
    """Why one video cannot be sent as a reel / story ("" = fine)."""
    nombre = f"«{asset.filename}»"
    es_reel = formato == "reel"
    if not _mime_video(asset):
        return f"{nombre} no es MP4 ni MOV"
    if es_reel and _mime_video(asset) != "video/mp4":
        return f"{nombre} no es MP4 (los reels se publican solos en MP4)"
    tope = REEL_MAX_BYTES if es_reel else STORY_VIDEO_MAX_BYTES
    if asset.file_size and asset.file_size > tope:
        return f"{nombre} pesa más de {tope // MB} MB, el máximo {'del reel' if es_reel else 'de una historia'}"
    seg_min, seg_max = (REEL_SEG_MIN, REEL_SEG_MAX) if es_reel else (STORY_SEG_MIN, STORY_SEG_MAX)
    if not asset.duration:
        return f"no se pudo comprobar la duración de {nombre}"
    if not (seg_min <= asset.duration <= seg_max):
        return f"{nombre} dura {asset.duration:.0f} s y {'el reel' if es_reel else 'la historia'} admite de {seg_min} a {seg_max} s"
    return _problema_de_vertical(asset)


def _problema_de_vertical(asset) -> str:
    if not (asset.width and asset.height):
        return f"no se pudo comprobar la proporción de «{asset.filename}»"
    if not (VERTICAL_MIN <= asset.width / asset.height <= VERTICAL_MAX):
        return f"«{asset.filename}» no es vertical 9:16"
    return ""


def _motivo_reel_o_historia(pp, formato, medios, texto) -> str:
    if formato == "reel" and len(medios) != 1:
        return "un reel lleva un solo video"
    if formato == "story" and not (1 <= len(medios) <= IG_MAX_HISTORIAS):
        return f"un grupo de historias lleva de 1 a {IG_MAX_HISTORIAS} láminas y esta pieza tiene {len(medios)}"
    asset = medios[0]
    if formato == "reel":
        if asset.media_type != "video":
            return "un reel necesita un video"
        if len(texto) > IG_MAX_TEXTO:
            return f"el texto tiene {len(texto)} caracteres e Instagram admite {IG_MAX_TEXTO}"
        if len(re.findall(r"(?<!\w)#\w+", texto)) > IG_MAX_HASHTAGS:
            return f"el texto tiene más de {IG_MAX_HASHTAGS} hashtags, el máximo de Instagram"
        return _problema_de_video(asset, "reel")
    # story
    if lleva_sticker(pp):
        return (
            "la historia lleva un sticker nativo (encuesta, preguntas...) que no se puede poner por la API; "
            "publícala a mano, o marca publicar_sin_sticker si sale con el recuadro del diseño"
        )
    # One story per lámina, in the order loaded: every lámina must pass on its own.
    for lamina in medios:
        if lamina.media_type == "video":
            problema = _problema_de_video(lamina, "story")
        elif lamina.media_type == "image":
            problema = _problema_de_imagen(lamina, "instagram", vertical=True)
        else:
            problema = f"el archivo «{lamina.filename}» no es una imagen ni un video que se pueda publicar solo"
        if problema:
            return problema
    return ""


def motivo_manual_meta(pp, conexion) -> str:
    """Why this piece cannot be published automatically ("" = it can)."""
    red = red_de(pp.social_account) or pp.social_account.platform
    nombre = NOMBRE_RED.get(red, red)
    if conexion is None or conexion.cuenta_real_id is None:
        return f"la cuenta real de {nombre} todavía no está conectada"
    if not conexion.lista:
        return f"la conexión de {nombre} venció o se cayó y hay que reconectarla"
    if hasattr(pp, "publicacion_meta"):
        return "ya hubo un intento automático con esta pieza (se revisa a mano para no duplicar)"
    if pp.platform_specific_media:
        return "la pieza tiene archivos propios para este canal, que la publicación automática no maneja"
    pendientes = puntos_pendientes(pp)
    if pendientes:
        return f"el texto todavía tiene puntos sin confirmar ({pendientes[0][:120]})"
    pista = (pp.platform_extra or {}).get("post_type")
    if red == "facebook" and pista in TIPOS_MANUALES_FB:
        return "los reels, historias y videos de Facebook todavía no se publican solos"

    texto = (pp.effective_caption or "").strip()
    medios = medios_de_pieza(pp)
    if not texto and not medios:
        return "la pieza no tiene texto ni imágenes"
    if red == "instagram":
        formato = formato_instagram(pp, medios)
        if formato in ("reel", "story"):
            return _motivo_reel_o_historia(pp, formato, medios, texto)
    for asset in medios:
        if asset.media_type == "video":
            return "los videos de Facebook y los videos dentro de un carrusel todavía no se publican solos"
        if asset.media_type != "image":
            return f"el archivo «{asset.filename}» no es una imagen que se pueda publicar sola"

    if red == "instagram":
        if not medios:
            return "Instagram necesita al menos una imagen"
        if len(texto) > IG_MAX_TEXTO:
            return f"el texto tiene {len(texto)} caracteres e Instagram admite {IG_MAX_TEXTO}"
        if len(re.findall(r"(?<!\w)#\w+", texto)) > IG_MAX_HASHTAGS:
            return f"el texto tiene más de {IG_MAX_HASHTAGS} hashtags, el máximo de Instagram"
        if len(re.findall(r"(?<!\w)@\w+", texto)) > IG_MAX_MENCIONES:
            return f"el texto tiene más de {IG_MAX_MENCIONES} menciones, el máximo de Instagram"
        if len(medios) > IG_MAX_CARRUSEL:
            return f"el carrusel tiene {len(medios)} imágenes y se publican solas hasta {IG_MAX_CARRUSEL}"
    else:
        if len(texto) > FB_MAX_TEXTO:
            return f"el texto tiene {len(texto)} caracteres y Facebook admite {FB_MAX_TEXTO}"
        if len(medios) > FB_MAX_FOTOS:
            return f"tiene {len(medios)} fotos y se publican solas hasta {FB_MAX_FOTOS}"
    for asset in medios:
        problema = _problema_de_imagen(asset, red)
        if problema:
            return problema
    return ""


# ---------------------------------------------------------------------------
# Adapter over BrightBean's own providers
# ---------------------------------------------------------------------------


class MetaError(Exception):
    """Meta clearly refused the request: nothing was published."""


class ResultadoInciertoMetaError(MetaError):
    """The request may have reached Meta: the post may or may not exist."""


@dataclass
class PublicadoMeta:
    post_id: str
    url: str
    # One entry per published item ({"id", "url"}): a story group has one per lámina.
    items: list = field(default_factory=list)


class ParcialMetaError(ResultadoInciertoMetaError):
    """A story group stopped half way: ``publicadas`` already went out and must NOT be
    published again."""

    def __init__(self, mensaje, publicadas):
        super().__init__(mensaje)
        self.publicadas = publicadas


def tipo_de_publicacion(red: str, n_medios: int, formato: str = ""):
    from providers.types import PostType

    if red == "instagram":
        if formato == "reel":
            return PostType.REEL
        if formato == "story":
            return PostType.STORY
        return PostType.CAROUSEL if n_medios > 1 else PostType.IMAGE
    return PostType.IMAGE if n_medios else PostType.TEXT


def _es_rechazo_claro(exc) -> bool:
    """A refusal by the platform before anything was written (safe to call a failure)."""
    from providers.exceptions import APIError, RateLimitError

    if isinstance(exc, RateLimitError):
        return True
    if getattr(exc, "retryable", True) is False:
        return True
    status = getattr(exc, "status_code", None)
    return isinstance(exc, APIError) and status is not None and 400 <= status < 500


class PublicadorMeta:
    """Publishes ONE piece through the existing provider for ``cuenta`` (the real,
    connected account). Never retried here or by callers."""

    def publicar(
        self,
        *,
        cuenta: SocialAccount,
        pieza_id,
        texto: str,
        urls: list[str],
        tipos: list[str],
        formato: str = "",
    ) -> PublicadoMeta:
        from providers.types import PublishContent

        red = "facebook" if cuenta.platform == "facebook" else "instagram"
        extra = {}
        if cuenta.platform == "facebook":
            extra["page_id"] = cuenta.account_platform_id
        elif cuenta.platform == "instagram":
            extra["ig_user_id"] = cuenta.account_platform_id
        try:
            # Same token resolution (and refresh) the publishing engine uses.
            from apps.publisher.engine import _provider_and_access_token

            provider, token = _provider_and_access_token(cuenta)
        except Exception as exc:
            raise MetaError(f"No se pudo preparar la conexión con {NOMBRE_RED[red]}: {exc}") from exc

        # A story group is one story per lámina, in the order loaded (Instagram has no
        # multi-item story); everything else is a single call.
        if formato == "story":
            lotes = [([u], [t]) for u, t in zip(urls, tipos)]
        else:
            lotes = [(urls, tipos)]
        items = []
        for n, (urls_n, tipos_n) in enumerate(lotes):
            contenido = PublishContent(
                text="" if formato == "story" else texto,  # stories carry no caption
                media_urls=urls_n,
                media_types=tipos_n,
                post_type=tipo_de_publicacion(red, len(urls_n), formato),
                extra=extra,
                # Stable per piece (the engine uses the same shape); Meta ignores it,
                # but a provider that honours it would also be protected.
                idempotency_key=f"brightbean-{pieza_id}" + (f"-{n}" if len(lotes) > 1 else ""),
            )
            try:
                items.append(self._publicar_uno(provider, token, contenido, red))
            except MetaError as exc:
                if not items:
                    raise
                raise ParcialMetaError(
                    f"Se publicaron {len(items)} de {len(lotes)} historias antes de fallar la {n + 1}: {exc}. "
                    "NO publiques las ya publicadas otra vez.",
                    publicadas=items,
                ) from exc
        if len(items) == 1:
            return PublicadoMeta(post_id=items[0]["id"], url=items[0]["url"], items=items)
        return PublicadoMeta(
            post_id=",".join(i["id"] for i in items), url=items[0]["url"], items=items
        )

    def _publicar_uno(self, provider, token, contenido, red) -> dict:
        from providers.exceptions import ProviderError

        try:
            resultado = provider.publish_post(token, contenido)
        except ProviderError as exc:
            if _es_rechazo_claro(exc):
                raise MetaError(str(exc)) from exc
            raise ResultadoInciertoMetaError(str(exc)) from exc
        except Exception as exc:  # timeouts, dropped connections: outcome unknown
            raise ResultadoInciertoMetaError(f"La llamada a {NOMBRE_RED[red]} se cortó: {exc}") from exc
        if not resultado.platform_post_id:
            raise ResultadoInciertoMetaError(
                f"{NOMBRE_RED[red]} dijo que salió, pero la respuesta no trae el id de la publicación."
            )
        url = resultado.url or ""
        if red == "instagram":
            url = self._enlace_real(provider, token, str(resultado.platform_post_id)) or url
        return {"id": str(resultado.platform_post_id), "url": url}

    @staticmethod
    def _enlace_real(provider, token, media_id) -> str:
        """The provider builds ``/p/<media id>/``, which is not a working Instagram
        link. Ask Meta for the real permalink; if it fails the post is still published."""
        try:
            enlace = provider._get_media_fields(token, media_id).get("permalink")
        except Exception:
            return ""
        return enlace if isinstance(enlace, str) and enlace.startswith("https://") else ""


def tope_diario() -> int:
    """Soft daily cap per workspace and network (Instagram allows 50 per 24 h)."""
    return getattr(settings, "META_AUTO_MAX_POR_DIA", 25)
