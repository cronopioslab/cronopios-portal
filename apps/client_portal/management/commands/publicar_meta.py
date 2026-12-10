"""Cronopios: publish client-approved pieces to Instagram and Facebook.

    python manage.py publicar_meta [--dry-run] [--espacio X] [--red instagram|facebook] [--incluir-apagados]

Run every 5 minutes by the cronopios-meta timer (see deploy/cronopios-update.sh).
Same pattern and same safety rules as ``publicar_linkedin``:

  * only approved pieces (the last approval-trail entry is an approval, by the
    client or by the team on the client's behalf), due, on the workspace's
    validation channel or on its linked real account, in a workspace whose switch
    for that network is ON (off by default); the 2-hour rule and the "pendiente"
    stop-words still apply, and editing an approved piece asks for approval again;
  * the piece is moved to ``publishing`` and a unique ``PublicacionMeta`` row is
    committed BEFORE Meta is called, under a row lock;
  * a failure ends in ``failed`` with the reason and an email, never retried:
    Meta documents no idempotency, so a retry could post twice.

Anything it cannot publish stays ``approved`` and keeps showing up in the 08:00
manual email with a note saying why.
"""

import logging
import uuid
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.client_portal.linkedin import (
    aprobacion_vigente,
    medios_de_pieza,
    momento_publicacion,
    sincronizar_post_padre,
    ultima_accion_de_aprobacion,
    url_publica_medio,
    vencida,
)
from apps.client_portal.meta import (
    CUENTAS_REALES,
    NOMBRE_RED,
    REDES,
    MetaError,
    ParcialMetaError,
    PublicadorMeta,
    ResultadoInciertoMetaError,
    es_canal_meta_publicable,
    formato_instagram,
    motivo_manual_meta,
    red_de,
    tope_diario,
)
from apps.client_portal.models import AvisoMeta, ConexionMeta, PublicacionMeta
from apps.composer.models import PlatformPost
from apps.members.models import OrgMembership
from apps.social_accounts.models import SocialAccount

logger = logging.getLogger(__name__)


def _atraso_max():
    return getattr(settings, "META_AUTO_MAX_ATRASO_HORAS", 2)


# Only pieces approved this recently can trigger a "late" / "needs a hand" e-mail,
# so switching a client on never reports the old pieces it published by hand.
VENTANA_AVISO = timedelta(days=3)


class Command(BaseCommand):
    help = "Publica en Instagram y Facebook las piezas aprobadas cuya hora ya llegó."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Muestra qué publicaría, sin llamar a Meta ni cambiar nada."
        )
        parser.add_argument("--espacio", default="", help="Solo este espacio de trabajo (nombre o id).")
        parser.add_argument("--red", choices=REDES, default="", help="Solo esta red.")
        parser.add_argument(
            "--incluir-apagados",
            action="store_true",
            help="Solo con --dry-run: incluye espacios con el interruptor apagado.",
        )
        parser.add_argument("--max-piezas", type=int, default=5, help="Tope de piezas por corrida (por defecto 5).")

    # ------------------------------------------------------------------

    def handle(self, *args, **opts):
        dry = opts["dry_run"]
        if opts["incluir_apagados"] and not dry:
            raise CommandError("--incluir-apagados solo se puede usar junto con --dry-run.")

        ahora = timezone.now()
        redes = [opts["red"]] if opts["red"] else list(REDES)
        conexiones = ConexionMeta.objects.filter(red__in=redes)
        if not (dry and opts["incluir_apagados"]):
            conexiones = conexiones.filter(auto_publicar=True)
        # Per connection: its validation channel, or the real account linked to it.
        canales = Q(pk__in=[])
        for c in conexiones:
            canales |= Q(
                post__workspace_id=c.workspace_id,
                social_account__platform=c.red,
                social_account__account_platform_id__startswith=SocialAccount.VALIDATION_PLACEHOLDER_PREFIX,
            ) & ~Q(social_account__account_handle__contains="@")
            if c.cuenta_real_id:
                canales |= Q(post__workspace_id=c.workspace_id, social_account_id=c.cuenta_real_id)
        qs = (
            PlatformPost.objects.filter(status="approved")
            .filter(canales)
            .annotate(cuando=Coalesce("scheduled_at", "post__scheduled_at", "post__proposed_publish_at"))
            .exclude(cuando__isnull=True)
            .filter(cuando__lte=ahora, cuando__gte=ahora - VENTANA_AVISO - timedelta(days=4))
            .select_related("post", "post__workspace", "social_account")
            .order_by("cuando")
        )
        if opts["espacio"]:
            qs = self._filtrar_espacio(qs, opts["espacio"])

        candidatas = list(qs.distinct())
        if not dry:
            self._avisar_las_que_no_salen(candidatas, ahora)
        ids = [pp.id for pp in candidatas if vencida(pp, ahora, _atraso_max())][: opts["max_piezas"]]
        if not ids:
            self.stdout.write("No hay piezas de Instagram o Facebook para publicar.")
            return

        publicador = None if dry else PublicadorMeta()
        cuentas = {"publicada": 0, "fallida": 0, "omitida": 0}
        for pp_id in ids:
            cuentas[self._procesar(pp_id, dry=dry, publicador=publicador)] += 1
        self.stdout.write(
            f"{'[dry-run] ' if dry else ''}Meta: {cuentas['publicada']} publicada(s), "
            f"{cuentas['fallida']} fallida(s), {cuentas['omitida']} omitida(s)."
        )

    def _filtrar_espacio(self, qs, texto):
        from apps.workspaces.models import Workspace

        try:
            filtro = {"id": uuid.UUID(texto)}
        except ValueError:
            filtro = {"name__iexact": texto}
        ids = list(Workspace.objects.filter(**filtro).values_list("id", flat=True))
        if not ids:
            raise CommandError(f"No encuentro el espacio «{texto}».")
        return qs.filter(post__workspace_id__in=ids)

    # ------------------------------------------------------------------

    def _conexion(self, pp):
        return (
            ConexionMeta.objects.filter(workspace_id=pp.post.workspace_id, red=red_de(pp.social_account))
            .select_related("cuenta_real")
            .first()
        )

    def _publicadas_hoy(self, pp) -> int:
        return PublicacionMeta.objects.filter(
            platform_post__post__workspace_id=pp.post.workspace_id,
            platform_post__social_account__platform__in=CUENTAS_REALES[red_de(pp.social_account)],
            created_at__gte=timezone.now() - timedelta(hours=24),
        ).count()

    def _puede_publicarse(self, pp, conexion) -> bool:
        """Every condition, checked again under the row lock."""
        if pp.status != "approved":
            return False
        if conexion is None or not conexion.auto_publicar:
            return False
        if not es_canal_meta_publicable(pp.social_account, conexion):
            return False
        if not vencida(pp, max_horas=_atraso_max()):
            return False
        if not aprobacion_vigente(pp):
            return False
        return not motivo_manual_meta(pp, conexion)

    def _procesar(self, pp_id, *, dry, publicador) -> str:
        if dry:
            return self._simular(pp_id)

        # 1. Claim under a row lock; commit the "publishing" mark before calling Meta.
        try:
            with transaction.atomic():
                pp = (
                    PlatformPost.objects.select_for_update(of=("self",))
                    .select_related("post", "post__workspace", "social_account")
                    .get(id=pp_id)
                )
                conexion = self._conexion(pp)
                if not self._puede_publicarse(pp, conexion):
                    return "omitida"
                if self._publicadas_hoy(pp) >= tope_diario():
                    logger.warning(
                        "Meta: tope diario alcanzado en %s; la pieza %s espera.", pp.post.workspace_id, pp.id
                    )
                    return "omitida"
                with transaction.atomic():  # savepoint: the unique row is the last guard
                    publicacion = PublicacionMeta.objects.create(platform_post=pp)
                pp.transition_to("publishing")
                pp.save(update_fields=[*PlatformPost.TRANSITION_FIELDS, "updated_at"])
        except IntegrityError:
            logger.warning("Meta: la pieza %s ya tenía un intento registrado; se omite.", pp_id)
            return "omitida"
        except PlatformPost.DoesNotExist:
            return "omitida"

        # 2. Publish. From here on a failure is final: no retries.
        medios = medios_de_pieza(pp)
        try:
            publicado = publicador.publicar(
                cuenta=conexion.cuenta_real,
                pieza_id=pp.id,
                texto=(pp.effective_caption or "").strip(),
                urls=[url_publica_medio(a) for a in medios],
                tipos=[a.media_type for a in medios],
                formato=formato_instagram(pp, medios) if red_de(pp.social_account) == "instagram" else "",
            )
        except ParcialMetaError as exc:
            self._fallar(pp, publicacion, str(exc), incierto=True, items=exc.publicadas)
            return "fallida"
        except ResultadoInciertoMetaError as exc:
            self._fallar(pp, publicacion, str(exc), incierto=True)
            return "fallida"
        except MetaError as exc:
            self._fallar(pp, publicacion, str(exc), incierto=False)
            return "fallida"
        except Exception as exc:
            logger.exception("Meta: error inesperado con la pieza %s", pp.id)
            self._fallar(pp, publicacion, f"Error inesperado: {exc}", incierto=True)
            return "fallida"

        # 3. Record the outcome.
        try:
            with transaction.atomic():
                pp = PlatformPost.objects.select_for_update(of=("self",)).select_related("post").get(id=pp.id)
                pp.transition_to("published")
                pp.platform_post_id = publicado.post_id
                pp.publish_error = ""
                pp.save(update_fields=[*PlatformPost.TRANSITION_FIELDS, "updated_at"])
                publicacion.estado = PublicacionMeta.Estado.PUBLICADA
                publicacion.post_id = publicado.post_id
                publicacion.post_url = publicado.url
                publicacion.formato = self._formato(pp, medios)
                publicacion.cuenta = self._cuenta(conexion)
                publicacion.items = publicado.items
                publicacion.publicada_at = timezone.now()
                publicacion.save()
                sincronizar_post_padre(pp.post)
        except Exception:
            logger.exception("Meta: salió la pieza %s (%s) pero no se pudo registrar", pp.id, publicado.post_id)
            self._correo(
                pp,
                "URGENTE: salió publicada pero no se pudo registrar",
                f"La pieza salió en {NOMBRE_RED[red_de(pp.social_account)]} ({publicado.url or publicado.post_id}) "
                "pero no se pudo guardar en el panel.\n"
                "Revisa la pieza a mano: puede quedar marcada como fallida sin serlo. NO la publiques otra vez.",
            )
            return "fallida"

        red = NOMBRE_RED[red_de(pp.social_account)]
        self._correo(
            pp,
            f"Publicada en {red}: {self._nombre(pp)}",
            f"Se publicó sola en {red} de {pp.post.workspace.name}.\n\n"
            f"Id de la publicación: {publicado.post_id}\n"
            f"Enlace: {publicado.url or '(sin enlace; búscala en la página)'}\n"
            f"Abrir en el panel: {self._enlace_panel(pp)}\n",
        )
        return "publicada"

    # ------------------------------------------------------------------

    def _simular(self, pp_id) -> str:
        pp = (
            PlatformPost.objects.select_related("post", "post__workspace", "social_account")
            .filter(id=pp_id, status="approved")
            .first()
        )
        if pp is None:
            return "omitida"
        ws = pp.post.workspace
        red = NOMBRE_RED[red_de(pp.social_account)]
        conexion = self._conexion(pp)
        tz = ZoneInfo(ws.effective_timezone or "UTC")
        cuando = momento_publicacion(pp).astimezone(tz)
        cabecera = f"{ws.name} · {red} · pieza {pp.post_id} · {cuando:%d/%m %H:%M} ({ws.effective_timezone})"
        if not aprobacion_vigente(pp):
            self.stdout.write(f"[dry-run] NO publicaría (la última acción no es una aprobación): {cabecera}")
            return "omitida"
        motivo = motivo_manual_meta(pp, conexion)
        if motivo:
            self.stdout.write(f"[dry-run] iría a MANUAL: {cabecera}\n    motivo: {motivo}")
            return "omitida"
        apagado = "" if conexion.auto_publicar else "  (interruptor APAGADO: hoy NO se publicaría)"
        self.stdout.write(f"[dry-run] publicaría: {cabecera}{apagado}")
        self.stdout.write(f"    con la cuenta: {conexion.cuenta_real.account_name}")
        self.stdout.write(f"    texto: {(pp.effective_caption or '').strip()[:200]}")
        medios = medios_de_pieza(pp)
        if red_de(pp.social_account) == "instagram":
            self.stdout.write(f"    formato: {formato_instagram(pp, medios)}")
        for i, asset in enumerate(medios, 1):
            self.stdout.write(f"    {'video' if asset.media_type == 'video' else 'imagen'} {i}: {url_publica_medio(asset)}")
        return "omitida"

    # -- pieces that will NOT go out by themselves -------------------------

    def _avisar_las_que_no_salen(self, candidatas, ahora):
        """One e-mail per approval for a client-approved, due piece that Meta
        publishing will not take: approved more than the allowed delay after its
        time (it is NOT published: a new time is suggested) or needing a hand."""
        for pp in candidatas:
            ultima = ultima_accion_de_aprobacion(pp)
            if ultima is None or not aprobacion_vigente(pp) or ahora - ultima.created_at > VENTANA_AVISO:
                continue
            if hasattr(pp, "publicacion_meta"):
                continue  # it already had an attempt, with its own e-mail
            if not vencida(pp, ahora, _atraso_max()):
                tipo, detalle = AvisoMeta.Tipo.TARDE, ""
            else:
                detalle = motivo_manual_meta(pp, self._conexion(pp))
                if not detalle:
                    continue
                tipo = AvisoMeta.Tipo.MANUAL
            try:
                with transaction.atomic():
                    AvisoMeta.objects.create(platform_post=pp, tipo=tipo, aprobacion_id=ultima.id, detalle=detalle)
            except IntegrityError:
                continue  # already warned for this approval
            self._avisar(pp, tipo, detalle, ahora)

    def _hora_sugerida(self, pp, ahora):
        """The piece's clock time, today or the next day, at least 30 min from now."""
        tz = ZoneInfo(pp.post.workspace.effective_timezone or "UTC")
        cuando = momento_publicacion(pp).astimezone(tz)
        sugerida = ahora.astimezone(tz).replace(hour=cuando.hour, minute=cuando.minute, second=0, microsecond=0)
        while sugerida < ahora.astimezone(tz) + timedelta(minutes=30):
            sugerida += timedelta(days=1)
        return sugerida

    def _avisar(self, pp, tipo, detalle, ahora):
        red = NOMBRE_RED[red_de(pp.social_account)]
        ws = pp.post.workspace
        if tipo == AvisoMeta.Tipo.TARDE:
            tz = ZoneInfo(ws.effective_timezone or "UTC")
            propuesta = momento_publicacion(pp).astimezone(tz)
            sugerida = self._hora_sugerida(pp, ahora)
            self._correo(
                pp,
                f"Aprobada tarde, no se publica sola en {red}: {self._nombre(pp)}",
                f"La pieza se aprobó pasadas más de {_atraso_max()} horas de su hora propuesta "
                f"({propuesta:%d/%m %H:%M}), así que NO se publica sola.\n\n"
                f"Hora nueva que te propongo: {sugerida:%d/%m %H:%M} ({ws.effective_timezone}).\n"
                f"Cambia la hora propuesta de la pieza y sale sola a esa hora; "
                f"cambiar solo la hora no pide otra aprobación al cliente.\n\n"
                f"Abrir en el panel: {self._enlace_panel(pp)}\n",
            )
        else:
            self._correo(
                pp,
                f"No se publica sola en {red}, queda a mano: {self._nombre(pp)}",
                f"La pieza de {ws.name} está aprobada, pero no se puede publicar sola en {red}:\n\n"
                f"{detalle}\n\nQueda en el aviso de las 8:00 para publicarla a mano, "
                f"o corrígela en el panel (si cambias el contenido, el cliente la vuelve a aprobar).\n\n"
                f"Abrir en el panel: {self._enlace_panel(pp)}\n",
            )

    def _formato(self, pp, medios) -> str:
        if red_de(pp.social_account) == "instagram":
            return formato_instagram(pp, medios)
        return "foto" if medios else "texto"

    def _cuenta(self, conexion) -> str:
        cuenta = conexion.cuenta_real
        return (cuenta.account_handle or cuenta.account_name or "")[:255] if cuenta else ""

    def _fallar(self, pp, publicacion, motivo, *, incierto, items=None):
        try:
            with transaction.atomic():
                pp = (
                    PlatformPost.objects.select_for_update(of=("self",))
                    .select_related("post", "post__workspace", "social_account")
                    .get(id=pp.id)
                )
                pp.transition_to("failed")
                pp.publish_error = motivo[:2000]
                pp.save(update_fields=[*PlatformPost.TRANSITION_FIELDS, "updated_at"])
                publicacion.estado = PublicacionMeta.Estado.FALLIDA
                publicacion.error = motivo[:2000]
                publicacion.resultado_incierto = incierto
                publicacion.items = items or []
                publicacion.formato = self._formato(pp, medios_de_pieza(pp))
                publicacion.cuenta = self._cuenta(self._conexion(pp))
                publicacion.save()
        except Exception:
            logger.exception("Meta: no se pudo marcar como fallida la pieza %s", pp.id)
        red = NOMBRE_RED.get(red_de(pp.social_account), "la red")
        aviso = (
            f"OJO: no se sabe si {red} alcanzó a crear la publicación. Revisa la página ANTES de publicar a mano."
            if incierto
            else f"Antes de publicar a mano, revisa igual {red} por si alcanzó a salir."
        )
        ya = ""
        if items:
            ya = "Ya salieron (no las publiques otra vez):\n" + "\n".join(f"- {i['url'] or i['id']}" for i in items) + "\n\n"
        self._correo(
            pp,
            f"No se pudo publicar en {red}: {self._nombre(pp)}",
            f"La pieza quedó como fallida en {pp.post.workspace.name}. No se reintenta sola para no duplicarla.\n\n"
            f"Motivo: {motivo}\n\n{ya}{aviso}\n\nAbrir en el panel: {self._enlace_panel(pp)}\n",
        )

    # -- email helpers -----------------------------------------------------

    def _nombre(self, pp):
        return (pp.post.title or pp.post.caption_snippet or str(pp.post_id))[:80]

    def _enlace_panel(self, pp):
        ws = pp.post.workspace
        return f"{getattr(settings, 'APP_URL', '').rstrip('/')}/workspace/{ws.id}/compose/{pp.post_id}/"

    def _correo(self, pp, asunto, cuerpo):
        org = pp.post.workspace.organization
        dueños = list(
            OrgMembership.objects.filter(organization=org, org_role="owner").values_list("user__email", flat=True)
        )
        if not dueños:
            logger.warning("Meta: no hay dueños a quienes avisar (%s)", asunto)
            return
        try:
            EmailMessage(subject=asunto, body=cuerpo, to=dueños).send()
        except Exception:
            logger.exception("Meta: no se pudo enviar el correo «%s»", asunto)
