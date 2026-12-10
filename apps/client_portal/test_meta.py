"""Tests for automatic Instagram / Facebook publishing. Meta is ALWAYS replaced by a
fake (the publisher, or the provider underneath the adapter): nothing here can
reach Meta."""

import datetime as dt
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.approvals.models import ApprovalAction
from apps.approvals.services import approve_post
from apps.client_portal.meta import (
    MetaError,
    PublicadoMeta,
    PublicadorMeta,
    ResultadoInciertoMetaError,
    motivo_manual_meta,
)
from apps.client_portal.models import ConexionMeta, PublicacionMeta
from apps.client_portal.test_cronopios import CronopiosPortalBase
from apps.composer.models import PlatformPost
from apps.composer.services import create_post, publish_blocker
from apps.media_library.models import MediaAsset
from apps.social_accounts.models import SocialAccount
from providers.exceptions import APIError, PublishError, RateLimitError
from providers.types import PostType, PublishResult

CMD = "apps.client_portal.management.commands.publicar_meta.PublicadorMeta"


class FakePublicador:
    """Records every publish; can be told to fail."""

    def __init__(self, error=None):
        self.llamadas = []
        self.error = error
        self.al_publicar = None

    def publicar(self, **kwargs):
        self.llamadas.append(kwargs)
        if self.al_publicar:
            self.al_publicar()
        if self.error:
            raise self.error
        return PublicadoMeta(
            post_id="17900000000000001",
            url="https://www.instagram.com/p/ABC/",
            items=[{"id": "17900000000000001", "url": "https://www.instagram.com/p/ABC/"}],
        )


class MetaBase(CronopiosPortalBase):
    def setUp(self):
        super().setUp()
        # self.account is the Instagram validation channel (from the base class)
        self.facebook = SocialAccount.objects.create(
            workspace=self.workspace,
            platform="facebook",
            account_platform_id=SocialAccount.VALIDATION_PLACEHOLDER_PREFIX + "facebook",
            account_name="Facebook (validación)",
        )
        self.ig_real = SocialAccount.objects.create(
            workspace=self.workspace,
            platform="instagram",
            account_platform_id="17841400000000000",
            account_name="Instagram real",
            oauth_access_token="token-de-prueba",
            connection_status="connected",
        )
        self.fb_real = SocialAccount.objects.create(
            workspace=self.workspace,
            platform="facebook",
            account_platform_id="100000000000000",
            account_name="Página real",
            oauth_access_token="token-de-prueba",
            connection_status="connected",
        )
        self.con_ig = ConexionMeta.objects.create(workspace=self.workspace, red="instagram", cuenta_real=self.ig_real)
        self.con_fb = ConexionMeta.objects.create(workspace=self.workspace, red="facebook", cuenta_real=self.fb_real)
        self.pasado = timezone.now() - dt.timedelta(minutes=10)

    def video(self, nombre="reel.mp4", ancho=1080, alto=1920, seg=30, peso=20 * 1024 * 1024, mime="video/mp4"):
        return MediaAsset.objects.create(
            organization=self.org,
            workspace=self.workspace,
            file=SimpleUploadedFile(nombre, b"x", content_type=mime),
            filename=nombre,
            media_type="video",
            mime_type=mime,
            file_size=peso,
            width=ancho,
            height=alto,
            duration=seg,
        )

    def prender(self, *redes):
        ConexionMeta.objects.filter(red__in=redes or ("instagram", "facebook")).update(auto_publicar=True)

    def jpg(self, nombre="foto.jpg", ancho=1080, alto=1080, mime="image/jpeg", tipo="image", peso=1000):
        return MediaAsset.objects.create(
            organization=self.org,
            workspace=self.workspace,
            file=SimpleUploadedFile(nombre, b"x", content_type=mime),
            filename=nombre,
            media_type=tipo,
            mime_type=mime,
            file_size=peso,
            width=ancho,
            height=alto,
        )

    def pieza(self, caption="Texto de la pieza", *, cuenta=None, por="client", proponer=None, medios=(), extra=None):
        post = create_post(
            workspace=self.workspace,
            social_account=cuenta or self.account,
            caption=caption,
            author=self.owner,
            proposed_publish_at=proponer or self.pasado,
            media_asset_ids=[m.id for m in medios] or None,
        )
        post = post[0] if isinstance(post, tuple) else post
        self._to_client(post)
        approve_post(post, self.client_user if por == "client" else self.owner, self.workspace)
        pp = post.platform_posts.get()
        if extra:
            pp.platform_extra = extra
            pp.save(update_fields=["platform_extra"])
        return pp

    def correr(self, fake=None, **opts):
        fake = fake or FakePublicador()
        salida = StringIO()
        with mock.patch(CMD, return_value=fake):
            call_command("publicar_meta", stdout=salida, **opts)
        return fake, salida.getvalue()


class PublishesTests(MetaBase):
    def test_publishes_a_client_approved_instagram_image_with_the_real_account(self):
        self.prender("instagram")
        pp = self.pieza("Hola Instagram", medios=[self.jpg("uno.jpg")])
        mail.outbox.clear()
        fake, _ = self.correr()

        self.assertEqual(len(fake.llamadas), 1)
        llamada = fake.llamadas[0]
        self.assertEqual(llamada["cuenta"], self.ig_real)  # the account with the token, not the placeholder
        self.assertEqual(llamada["texto"], "Hola Instagram")
        self.assertEqual(len(llamada["urls"]), 1)
        self.assertTrue(llamada["urls"][0].startswith("http") and "uno" in llamada["urls"][0])
        self.assertEqual(llamada["tipos"], ["image"])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "published")
        self.assertEqual(pp.platform_post_id, "17900000000000001")
        self.assertIsNotNone(pp.published_at)
        self.assertEqual(pp.publicacion_meta.estado, "publicada")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Publicada en Instagram", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["owner@example.com"])

    def test_publishes_a_facebook_text_only_post_with_the_page_account(self):
        self.prender("facebook")
        pp = self.pieza("Solo texto para Facebook", cuenta=self.facebook)
        fake, _ = self.correr()
        self.assertEqual(len(fake.llamadas), 1)
        self.assertEqual(fake.llamadas[0]["cuenta"], self.fb_real)
        self.assertEqual(fake.llamadas[0]["urls"], [])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "published")

    def test_each_network_follows_its_own_switch(self):
        self.prender("facebook")
        ig = self.pieza("ig", medios=[self.jpg()])
        fb = self.pieza("fb", cuenta=self.facebook)
        fake, _ = self.correr()
        self.assertEqual(len(fake.llamadas), 1)
        ig.refresh_from_db()
        fb.refresh_from_db()
        self.assertEqual((ig.status, fb.status), ("approved", "published"))

    def test_red_filter(self):
        self.prender()
        self.pieza("ig", medios=[self.jpg()])
        self.pieza("fb", cuenta=self.facebook)
        fake, _ = self.correr(red="facebook")
        self.assertEqual([c["cuenta"] for c in fake.llamadas], [self.fb_real])

    def test_a_piece_approved_by_the_team_on_the_clients_behalf_publishes_too(self):
        self.prender()
        pp = self.pieza(por="team", medios=[self.jpg()])
        fake, _ = self.correr()
        self.assertEqual(len(fake.llamadas), 1)
        pp.refresh_from_db()
        self.assertEqual(pp.status, "published")

    def test_a_piece_sent_back_after_its_approval_does_not_publish(self):
        from apps.approvals.models import ApprovalAction

        self.prender()
        pp = self.pieza(medios=[self.jpg()])
        ApprovalAction.objects.create(
            post=pp.post, platform_post=pp, user=self.owner, action=ApprovalAction.ActionType.SUBMITTED
        )
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])

    def test_time_not_reached_and_stale_pieces(self):
        self.prender()
        futuro = self.pieza(proponer=timezone.now() + dt.timedelta(hours=2), medios=[self.jpg()])
        viejo = self.pieza(proponer=timezone.now() - dt.timedelta(days=3), medios=[self.jpg("b.jpg")])
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])
        futuro.refresh_from_db()
        viejo.refresh_from_db()
        self.assertEqual((futuro.status, viejo.status), ("approved", "approved"))

    def test_switch_is_off_by_default(self):
        self.assertFalse(ConexionMeta.objects.filter(auto_publicar=True).exists())
        pp = self.pieza(medios=[self.jpg()])
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "approved")
        self.assertFalse(PublicacionMeta.objects.exists())

    def test_an_approved_piece_on_the_linked_real_account_publishes_too(self):
        self.prender()
        self.assertIn("validación", publish_blocker(self.account, media_types=set()))
        pieza_real = self.pieza(cuenta=self.ig_real, medios=[self.jpg()])
        fake, _ = self.correr()
        self.assertEqual([c["cuenta"] for c in fake.llamadas], [self.ig_real])
        pieza_real.refresh_from_db()
        self.assertEqual(pieza_real.status, "published")

    def test_a_real_account_not_linked_to_the_workspace_is_not_touched(self):
        self.prender()
        otra = SocialAccount.objects.create(
            workspace=self.workspace,
            platform="instagram",
            account_platform_id="17841400000000001",
            account_name="Otra cuenta real",
            oauth_access_token="token-de-prueba",
            connection_status="connected",
        )
        pp = self.pieza(cuenta=otra, medios=[self.jpg()])
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "approved")

    def test_a_scheduled_piece_on_the_real_account_is_left_to_the_engine(self):
        self.prender()
        pp = self.pieza(cuenta=self.ig_real, medios=[self.jpg()])
        PlatformPost.objects.filter(id=pp.id).update(status="scheduled", scheduled_at=self.pasado)
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])

    def test_linkedin_and_blog_channels_are_not_touched(self):
        self.prender()
        li = SocialAccount.objects.create(
            workspace=self.workspace,
            platform="linkedin_company",
            account_platform_id=SocialAccount.VALIDATION_PLACEHOLDER_PREFIX + "linkedin",
            account_name="LinkedIn",
        )
        pp = self.pieza(cuenta=li)
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "approved")

    def test_daily_cap_keeps_the_piece_waiting_without_failing_it(self):
        self.prender("instagram")
        with self.settings(META_AUTO_MAX_POR_DIA=1):
            primera = self.pieza("uno", medios=[self.jpg("a.jpg")])
            segunda = self.pieza("dos", medios=[self.jpg("b.jpg")])
            fake, _ = self.correr()
        self.assertEqual(len(fake.llamadas), 1)
        primera.refresh_from_db()
        segunda.refresh_from_db()
        self.assertEqual(sorted([primera.status, segunda.status]), ["approved", "published"])


class ManualFallbackTests(MetaBase):
    def motivo(self, pp, red="instagram"):
        return motivo_manual_meta(pp, ConexionMeta.objects.get(workspace=self.workspace, red=red))

    def test_instagram_reasons(self):
        casos = [
            ("no es JPEG", self.pieza(medios=[self.jpg("a.png", mime="image/png")])),
            ("8 MB", self.pieza(medios=[self.jpg("b.jpg", peso=9 * 1024 * 1024)])),
            ("proporción", self.pieza(medios=[self.jpg("c.jpg", ancho=3000, alto=1000)])),
            ("necesita al menos una imagen", self.pieza("solo texto")),
            ("2200", self.pieza("x" * 2201, medios=[self.jpg("d.jpg")])),
            ("hashtags", self.pieza(" ".join(f"#t{i}" for i in range(31)), medios=[self.jpg("e.jpg")])),
            ("duración", self.pieza(medios=[self.jpg("v.mp4", mime="video/mp4", tipo="video")])),
            ("un reel necesita un video", self.pieza(medios=[self.jpg("f.jpg")], extra={"post_type": "reel"})),
        ]
        for esperado, pp in casos:
            self.assertIn(esperado, self.motivo(pp), esperado)

    def test_facebook_reasons_and_what_it_accepts(self):
        self.assertEqual(self.motivo(self.pieza("texto", cuenta=self.facebook), "facebook"), "")
        png = self.pieza(cuenta=self.facebook, medios=[self.jpg("a.png", mime="image/png")])
        self.assertEqual(self.motivo(png, "facebook"), "")
        pesada = self.pieza(cuenta=self.facebook, medios=[self.jpg("b.jpg", peso=5 * 1024 * 1024)])
        self.assertIn("4 MB", self.motivo(pesada, "facebook"))

    def test_connection_problems(self):
        pp = self.pieza(medios=[self.jpg()])
        self.ig_real.connection_status = "disconnected"
        self.ig_real.save()
        self.assertIn("reconectarla", self.motivo(pp))
        self.con_ig.cuenta_real = None
        self.con_ig.save()
        self.assertIn("todavía no está conectada", self.motivo(pp))

    def test_unsupported_piece_is_not_published_and_shows_in_the_morning_email_with_a_note(self):
        self.prender("instagram")
        self.prender("facebook")
        pp = self.pieza("Un video suelto en Facebook", cuenta=self.facebook, medios=[self.video("clip.mp4")])
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "approved")
        mail.outbox.clear()
        call_command("aviso_publicar", stdout=StringIO())
        self.assertIn("Un video suelto", mail.outbox[0].body)
        self.assertIn("no se publica sola en Facebook porque los videos de Facebook", mail.outbox[0].body)


class IdempotencyAndFailureTests(MetaBase):
    def test_second_run_does_not_publish_again(self):
        self.prender()
        self.pieza(medios=[self.jpg()])
        fake, _ = self.correr()
        self.correr(fake)
        self.assertEqual(len(fake.llamadas), 1)

    def test_a_run_started_while_another_is_publishing_skips_the_piece(self):
        self.prender()
        pp = self.pieza(medios=[self.jpg()])
        fake = FakePublicador()
        segundos = []

        def reentrar():
            segundo = FakePublicador()
            segundos.append(segundo)
            with mock.patch(CMD, return_value=segundo):
                call_command("publicar_meta", stdout=StringIO())

        fake.al_publicar = reentrar
        self.correr(fake)
        self.assertEqual(len(fake.llamadas), 1)
        self.assertEqual(segundos[0].llamadas, [])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "published")

    def test_existing_attempt_record_blocks_a_second_attempt(self):
        self.prender()
        pp = self.pieza(medios=[self.jpg()])
        PublicacionMeta.objects.create(platform_post=pp, estado="fallida")
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])
        self.assertIn("intento automático", motivo_manual_meta(pp, self.con_ig))

    def test_piece_already_publishing_is_never_picked_up(self):
        self.prender()
        pp = self.pieza(medios=[self.jpg()])
        pp.transition_to("publishing")
        pp.save(update_fields=[*PlatformPost.TRANSITION_FIELDS, "updated_at"])
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])

    def test_clear_refusal_marks_failed_saves_reason_emails_and_is_not_retried(self):
        self.prender()
        pp = self.pieza(medios=[self.jpg()])
        mail.outbox.clear()
        fake = FakePublicador(error=MetaError("Instagram rechazó la imagen"))
        self.correr(fake)
        pp.refresh_from_db()
        self.assertEqual(pp.status, "failed")
        self.assertIn("rechazó la imagen", pp.publish_error)
        self.assertFalse(pp.publicacion_meta.resultado_incierto)
        self.assertIn("No se pudo publicar en Instagram", mail.outbox[0].subject)
        self.correr(fake)
        self.assertEqual(len(fake.llamadas), 1)

    def test_uncertain_outcome_is_flagged_and_warns_to_check_the_page(self):
        self.prender()
        pp = self.pieza(medios=[self.jpg()])
        mail.outbox.clear()
        self.correr(FakePublicador(error=ResultadoInciertoMetaError("se cortó")))
        pp.refresh_from_db()
        self.assertEqual(pp.status, "failed")
        self.assertTrue(pp.publicacion_meta.resultado_incierto)
        self.assertIn("no se sabe si Instagram", mail.outbox[0].body)

    def test_unexpected_exception_is_treated_as_uncertain(self):
        self.prender()
        pp = self.pieza(medios=[self.jpg()])
        self.correr(FakePublicador(error=RuntimeError("boom")))
        pp.refresh_from_db()
        self.assertEqual(pp.status, "failed")
        self.assertTrue(pp.publicacion_meta.resultado_incierto)


class DryRunTests(MetaBase):
    def test_dry_run_shows_what_it_would_publish_and_changes_nothing(self):
        self.prender()
        pp = self.pieza("Texto para ver", medios=[self.jpg("portada.jpg")])
        mail.outbox.clear()
        fake = FakePublicador()
        with mock.patch(CMD, return_value=fake) as clase:
            salida = StringIO()
            call_command("publicar_meta", dry_run=True, stdout=salida)
        texto = salida.getvalue()
        clase.assert_not_called()
        self.assertEqual(fake.llamadas, [])
        self.assertIn("publicaría", texto)
        self.assertIn("Instagram real", texto)
        self.assertIn("Texto para ver", texto)
        self.assertIn("portada", texto)
        pp.refresh_from_db()
        self.assertEqual(pp.status, "approved")
        self.assertFalse(PublicacionMeta.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_dry_run_with_switch_off_is_silent_unless_asked(self):
        self.pieza(medios=[self.jpg()])
        _, salida = self.correr(dry_run=True)
        self.assertIn("No hay piezas", salida)
        _, salida = self.correr(dry_run=True, incluir_apagados=True)
        self.assertIn("APAGADO", salida)

    def test_include_switched_off_is_refused_outside_dry_run(self):
        with self.assertRaises(CommandError):
            call_command("publicar_meta", incluir_apagados=True, stdout=StringIO())

    def test_dry_run_flags_manual_and_team_approved_pieces(self):
        self.prender()
        self.pieza("reel", medios=[self.jpg("v.mp4", mime="video/mp4", tipo="video")])
        self.pieza("equipo", por="team", medios=[self.jpg()])
        _, salida = self.correr(dry_run=True)
        self.assertIn("MANUAL", salida)
        self.assertIn("publicaría", salida)


class MorningNoticeTests(MetaBase):
    def aviso(self):
        mail.outbox.clear()
        call_command("aviso_publicar", stdout=StringIO())
        return mail.outbox[0].body if mail.outbox else ""

    def test_switch_off_piece_is_listed_exactly_as_before(self):
        self.pieza("Texto manual", proponer=timezone.now() - dt.timedelta(minutes=1), medios=[self.jpg()])
        cuerpo = self.aviso()
        self.assertIn("Texto manual", cuerpo)
        self.assertNotIn("no se publica sola", cuerpo)

    def test_switch_on_piece_that_will_publish_itself_is_not_listed(self):
        self.prender()
        self.pieza("La publica la máquina", proponer=timezone.now() - dt.timedelta(minutes=1), medios=[self.jpg()])
        self.assertEqual(self.aviso(), "")

    def test_switch_on_piece_stuck_for_over_an_hour_is_listed_with_a_warning(self):
        self.prender()
        self.pieza("Se quedó", proponer=timezone.now() - dt.timedelta(minutes=90), medios=[self.jpg()])
        cuerpo = self.aviso()
        self.assertIn("Se quedó", cuerpo)
        self.assertIn("debió publicarse sola", cuerpo)

    def test_team_approved_piece_publishes_itself_and_is_not_listed(self):
        self.prender()
        self.pieza(
            "Aprobó el equipo", por="team", proponer=timezone.now() - dt.timedelta(minutes=1), medios=[self.jpg()]
        )
        self.assertNotIn("Aprobó el equipo", self.aviso())

    def test_a_sticker_story_on_the_real_account_is_listed_to_publish_by_hand(self):
        self.prender()
        pp = self.pieza(
            "Encuesta de hoy",
            cuenta=self.ig_real,
            proponer=timezone.now() - dt.timedelta(minutes=1),
            medios=[self.jpg("e.jpg", ancho=1080, alto=1920)],
            extra={"post_type": "story"},
        )
        pp.post.internal_notes = "Poner sticker de encuesta"
        pp.post.save(update_fields=["internal_notes"])
        cuerpo = self.aviso()
        self.assertIn("Encuesta de hoy", cuerpo)
        self.assertIn("sticker", cuerpo)


class ConectarMetaTests(MetaBase):
    def setUp(self):
        super().setUp()
        ConexionMeta.objects.all().delete()

    def correr(self, *args):
        salida = StringIO()
        call_command("conectar_meta", "--espacio", "Cliente", *args, stdout=salida)
        return salida.getvalue()

    def test_links_the_only_real_account_and_leaves_the_switch_off(self):
        salida = self.correr("--red", "instagram")
        con = ConexionMeta.objects.get(red="instagram")
        self.assertEqual(con.cuenta_real, self.ig_real)
        self.assertFalse(con.auto_publicar)
        self.assertIn("apagada", salida)

    def test_never_links_the_validation_channel_as_the_real_account(self):
        SocialAccount.objects.filter(id=self.ig_real.id).delete()
        salida = self.correr("--red", "instagram")
        self.assertIsNone(ConexionMeta.objects.get(red="instagram").cuenta_real)
        self.assertIn("sin enlazar", salida)

    def test_asks_to_choose_when_there_are_several(self):
        SocialAccount.objects.create(
            workspace=self.workspace,
            platform="instagram_login",
            account_platform_id="999",
            account_name="Otra",
            oauth_access_token="t",
            connection_status="connected",
        )
        salida = self.correr("--red", "instagram")
        self.assertIn("--cuenta", salida)
        self.assertIsNone(ConexionMeta.objects.get(red="instagram").cuenta_real)

    def test_switch_needs_a_ready_connection_and_a_validation_channel(self):
        self.correr("--red", "facebook")
        SocialAccount.objects.filter(id=self.facebook.id).delete()
        with self.assertRaises(CommandError):
            self.correr("--red", "facebook", "--auto-publicar", "si")
        self.correr("--red", "facebook", "--crear-canal")
        self.correr("--red", "facebook", "--auto-publicar", "si")
        self.assertTrue(ConexionMeta.objects.get(red="facebook").auto_publicar)
        self.correr("--red", "facebook", "--auto-publicar", "no")
        self.assertFalse(ConexionMeta.objects.get(red="facebook").auto_publicar)

    def test_switch_refused_when_the_connection_is_down(self):
        self.correr("--red", "instagram")
        self.ig_real.connection_status = "disconnected"
        self.ig_real.save()
        with self.assertRaises(CommandError):
            self.correr("--red", "instagram", "--auto-publicar", "si")

    def test_unknown_account_and_workspace(self):
        with self.assertRaises(CommandError):
            self.correr("--red", "instagram", "--cuenta", "00000000-0000-0000-0000-000000000000")
        with self.assertRaises(CommandError):
            call_command("conectar_meta", "--espacio", "No existe", "--red", "instagram", stdout=StringIO())


class AdapterTests(MetaBase):
    """The adapter over BrightBean's own providers, with the provider faked."""

    def publicar(self, cuenta, provider, **kw):
        args = dict(cuenta=cuenta, pieza_id="abc", texto="t", urls=["https://x.example/media/a.jpg"], tipos=["image"])
        args.update(kw)
        with mock.patch("apps.publisher.engine._provider_and_access_token", return_value=(provider, "tok")):
            return PublicadorMeta().publicar(**args)

    def provider(self, **kw):
        p = mock.Mock()
        p.publish_post.return_value = PublishResult(platform_post_id="777", url="https://u.example/777")
        for k, v in kw.items():
            setattr(p.publish_post, k, v)
        return p

    def test_instagram_single_image_uses_the_ig_user_id_and_a_stable_key(self):
        p = self.provider()
        r = self.publicar(self.ig_real, p)
        contenido = p.publish_post.call_args.args[1]
        self.assertEqual(p.publish_post.call_args.args[0], "tok")
        self.assertEqual(contenido.post_type, PostType.IMAGE)
        self.assertEqual(contenido.extra, {"ig_user_id": "17841400000000000"})
        self.assertEqual(contenido.idempotency_key, "brightbean-abc")
        self.assertEqual(contenido.media_urls, ["https://x.example/media/a.jpg"])
        self.assertEqual((r.post_id, r.url), ("777", "https://u.example/777"))

    def test_instagram_several_images_is_a_carousel(self):
        p = self.provider()
        self.publicar(self.ig_real, p, urls=["https://x/a.jpg", "https://x/b.jpg"], tipos=["image", "image"])
        self.assertEqual(p.publish_post.call_args.args[1].post_type, PostType.CAROUSEL)

    def test_facebook_uses_the_page_id_and_text_or_photos(self):
        p = self.provider()
        self.publicar(self.fb_real, p, urls=[], tipos=[])
        contenido = p.publish_post.call_args.args[1]
        self.assertEqual((contenido.post_type, contenido.extra), (PostType.TEXT, {"page_id": "100000000000000"}))
        self.publicar(self.fb_real, p)
        self.assertEqual(p.publish_post.call_args.args[1].post_type, PostType.IMAGE)

    def test_clear_refusals_are_plain_failures(self):
        for exc in (
            PublishError("rechazada", retryable=False),
            APIError("mala petición", status_code=400),
            APIError("sin permiso", status_code=403),
            RateLimitError("demasiadas"),
        ):
            with self.assertRaises(MetaError) as ctx:
                self.publicar(self.ig_real, self.provider(side_effect=exc))
            self.assertNotIsInstance(ctx.exception, ResultadoInciertoMetaError, exc)

    def test_everything_else_is_uncertain(self):
        for exc in (
            APIError("caído", status_code=503),
            PublishError("Instagram container processing timed out"),
            TimeoutError("timeout"),
            ConnectionError("corte"),
        ):
            with self.assertRaises(ResultadoInciertoMetaError, msg=repr(exc)):
                self.publicar(self.ig_real, self.provider(side_effect=exc))

    def test_a_result_without_an_id_is_uncertain(self):
        p = self.provider()
        p.publish_post.return_value = PublishResult(platform_post_id="")
        with self.assertRaises(ResultadoInciertoMetaError):
            self.publicar(self.ig_real, p)

    def test_a_token_problem_fails_before_anything_is_sent(self):
        with (
            mock.patch("apps.publisher.engine._provider_and_access_token", side_effect=RuntimeError("sin token")),
            self.assertRaises(MetaError) as ctx,
        ):
            PublicadorMeta().publicar(cuenta=self.ig_real, pieza_id="a", texto="t", urls=[], tipos=[])
        self.assertNotIsInstance(ctx.exception, ResultadoInciertoMetaError)


class ApprovalRuleIsSharedTests(MetaBase):
    def test_a_newer_trail_entry_after_the_clients_approval_blocks_publishing(self):
        self.prender()
        pp = self.pieza(medios=[self.jpg()])
        ApprovalAction.objects.create(post=pp.post, platform_post=pp, user=self.owner, action="resubmitted")
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])


def _respuesta(datos):
    return mock.Mock(json=lambda: datos)


class ReelsTests(MetaBase):
    def test_a_client_approved_reel_is_published_as_a_reel(self):
        self.prender("instagram")
        pp = self.pieza("Mi reel #uno", medios=[self.video()])
        mail.outbox.clear()
        fake, _ = self.correr()
        self.assertEqual(len(fake.llamadas), 1)
        llamada = fake.llamadas[0]
        self.assertEqual((llamada["formato"], llamada["tipos"], llamada["texto"]), ("reel", ["video"], "Mi reel #uno"))
        self.assertTrue(llamada["urls"][0].startswith("http") and llamada["urls"][0].endswith(".mp4"))
        pp.refresh_from_db()
        self.assertEqual(pp.status, "published")
        self.assertEqual(pp.publicacion_meta.post_url, "https://www.instagram.com/p/ABC/")
        self.assertIn("Publicada en Instagram", mail.outbox[0].subject)

    def test_the_post_type_hint_also_makes_a_reel(self):
        pp = self.pieza(medios=[self.video()], extra={"post_type": "reel"})
        self.assertEqual(motivo_manual_meta(pp, self.con_ig), "")

    def test_reel_limits_go_to_manual_with_the_reason(self):
        casos = [
            ("MP4", self.pieza(medios=[self.video("a.mov", mime="video/quicktime")])),
            ("300 MB", self.pieza(medios=[self.video("b.mp4", peso=301 * MB_)])),
            ("dura 120 s", self.pieza(medios=[self.video("c.mp4", seg=120)])),
            ("dura 1 s", self.pieza(medios=[self.video("d.mp4", seg=1)])),
            ("duración", self.pieza(medios=[self.video("e.mp4", seg=0)])),
            ("vertical 9:16", self.pieza(medios=[self.video("f.mp4", ancho=1920, alto=1080)])),
            ("un solo video", self.pieza(medios=[self.video("g.mp4"), self.video("h.mp4")], extra={"post_type": "reel"})),
            ("2200", self.pieza("x" * 2201, medios=[self.video("i.mp4")])),
        ]
        for esperado, pp in casos:
            self.assertIn(esperado, motivo_manual_meta(pp, self.con_ig), esperado)

    def test_a_reel_approved_by_the_team_on_the_clients_behalf_is_published(self):
        self.prender("instagram")
        self.pieza("Aprobó el equipo", por="team", medios=[self.video()])
        fake, _ = self.correr()
        self.assertEqual([c["formato"] for c in fake.llamadas], ["reel"])

    def test_a_reel_is_published_once_even_if_the_command_runs_twice(self):
        self.prender("instagram")
        self.pieza("Mi reel", medios=[self.video()])
        fake = FakePublicador()
        self.correr(fake)
        self.correr(fake)
        self.assertEqual(len(fake.llamadas), 1)

    def test_a_failed_reel_is_marked_failed_and_the_owner_is_warned_without_retrying(self):
        self.prender("instagram")
        pp = self.pieza("Mi reel", medios=[self.video()])
        mail.outbox.clear()
        fake = FakePublicador(error=MetaError("Instagram container failed: formato no soportado"))
        self.correr(fake)
        self.correr(fake)
        pp.refresh_from_db()
        self.assertEqual((pp.status, len(fake.llamadas)), ("failed", 1))
        self.assertIn("formato no soportado", pp.publish_error)
        self.assertIn("No se pudo publicar en Instagram", mail.outbox[0].subject)

    def test_facebook_video_still_goes_to_manual(self):
        pp = self.pieza(cuenta=self.facebook, medios=[self.video()])
        self.assertIn("Facebook", motivo_manual_meta(pp, self.con_fb))

    def test_dry_run_shows_the_format_and_the_video(self):
        self.prender("instagram")
        self.pieza("Mi reel", medios=[self.video()])
        fake, salida = self.correr(dry_run=True)
        self.assertEqual(fake.llamadas, [])
        self.assertIn("formato: reel", salida)
        self.assertIn("video 1:", salida)


MB_ = 1024 * 1024


class HistoriasTests(MetaBase):
    def historia(self, medio, notas="", **kw):
        pp = self.pieza("", medios=[medio], extra={"post_type": "story"}, **kw)
        if notas:
            pp.post.internal_notes = notas
            pp.post.save(update_fields=["internal_notes"])
        return pp

    def test_a_story_image_and_a_story_video_are_published_as_stories(self):
        self.prender("instagram")
        ahora = timezone.now()
        self.historia(self.jpg("h1.jpg", ancho=1080, alto=1920), proponer=ahora - dt.timedelta(minutes=40))
        self.historia(self.video("h2.mp4", seg=15), proponer=ahora - dt.timedelta(minutes=20))
        fake, _ = self.correr()
        self.assertEqual([(c["formato"], c["tipos"]) for c in fake.llamadas], [("story", ["image"]), ("story", ["video"])])

    def test_each_story_of_a_group_is_its_own_piece_at_its_own_time(self):
        self.prender("instagram")
        ahora = timezone.now()
        self.historia(self.jpg("s1.jpg", ancho=1080, alto=1920), proponer=ahora - dt.timedelta(minutes=30))
        self.historia(self.jpg("s2.jpg", ancho=1080, alto=1920), proponer=ahora + dt.timedelta(hours=3))
        fake, _ = self.correr()
        self.assertEqual(len(fake.llamadas), 1)  # the second one is not due yet

    def test_a_story_needs_exactly_one_vertical_file(self):
        casos = [
            ("vertical 9:16", self.historia(self.jpg("a.jpg", ancho=1080, alto=1080))),
            ("no es JPEG", self.historia(self.jpg("b.png", ancho=1080, alto=1920, mime="image/png"))),
            ("dura 90 s", self.historia(self.video("c.mp4", seg=90))),
            ("100 MB", self.historia(self.video("d.mp4", peso=101 * MB_))),
        ]
        for esperado, pp in casos:
            self.assertIn(esperado, motivo_manual_meta(pp, self.con_ig), esperado)
        once = self.pieza(
            "", medios=[self.jpg(f"l{i}.jpg", ancho=1080, alto=1920) for i in range(11)], extra={"post_type": "story"}
        )
        self.assertIn("de 1 a 10 láminas", motivo_manual_meta(once, self.con_ig))

    def test_a_story_with_a_native_sticker_stays_manual(self):
        pp = self.historia(self.jpg("g.jpg", ancho=1080, alto=1920), notas="Poner sticker de encuesta: ¿Sí / No?")
        self.assertIn("sticker nativo", motivo_manual_meta(pp, self.con_ig))
        self.prender("instagram")
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])

    def test_a_sticker_story_can_go_out_with_the_design_box_if_marked(self):
        pp = self.historia(self.jpg("h.jpg", ancho=1080, alto=1920), notas="Sticker de encuesta")
        pp.platform_extra = {"post_type": "story", "publicar_sin_sticker": True}
        pp.save(update_fields=["platform_extra"])
        self.assertEqual(motivo_manual_meta(pp, self.con_ig), "")

    def test_internal_notes_are_never_sent_to_instagram(self):
        self.prender("instagram")
        self.historia(self.jpg("i.jpg", ancho=1080, alto=1920), notas="Nota interna: fondo azul")
        fake, _ = self.correr()
        self.assertNotIn("azul", str(fake.llamadas))


class FrenosYAtrasoTests(MetaBase):
    def test_text_with_open_points_is_not_published_and_the_owner_is_warned_once(self):
        self.prender("instagram")
        pp = self.pieza("Gran lanzamiento. Confirmar con Lennin el precio", medios=[self.jpg()])
        mail.outbox.clear()
        fake, _ = self.correr()
        self.correr(fake)
        self.assertEqual(fake.llamadas, [])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "approved")
        avisos = [m for m in mail.outbox if "queda a mano" in m.subject]
        self.assertEqual(len(avisos), 1)  # not repeated every 5 minutes
        self.assertIn("puntos sin confirmar", avisos[0].body)
        self.assertIn("Confirmar con Lennin", avisos[0].body)

    def test_pendiente_and_por_definir_also_stop_it_and_internal_notes_count(self):
        for texto in ("Precio por definir", "Pendiente: foto"):
            pp = self.pieza(texto, medios=[self.jpg()])
            self.assertIn("sin confirmar", motivo_manual_meta(pp, self.con_ig))
        pp = self.pieza("Texto limpio", medios=[self.jpg()])
        pp.post.internal_notes = "pendiente de confirmar el enlace"
        pp.post.save(update_fields=["internal_notes"])
        self.assertIn("sin confirmar", motivo_manual_meta(pp, self.con_ig))

    def test_approved_more_than_two_hours_after_its_time_is_not_published_and_suggests_a_new_time(self):
        self.prender("instagram")
        pp = self.pieza("Llegó tarde", proponer=timezone.now() - dt.timedelta(hours=3), medios=[self.jpg()])
        mail.outbox.clear()
        fake, _ = self.correr()
        self.correr(fake)
        self.assertEqual(fake.llamadas, [])
        pp.refresh_from_db()
        self.assertEqual(pp.status, "approved")
        avisos = [m for m in mail.outbox if "Aprobada tarde" in m.subject]
        self.assertEqual(len(avisos), 1)
        self.assertIn("Hora nueva que te propongo", avisos[0].body)

    def test_approved_within_two_hours_of_its_time_is_published_right_away(self):
        self.prender("instagram")
        self.pieza("Un poco tarde", proponer=timezone.now() - dt.timedelta(minutes=110), medios=[self.jpg()])
        fake, _ = self.correr()
        self.assertEqual(len(fake.llamadas), 1)

    def test_a_time_still_ahead_waits_for_its_time(self):
        self.prender("instagram")
        self.pieza("Mañana", proponer=timezone.now() + dt.timedelta(hours=5), medios=[self.jpg()])
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])

    def test_editing_an_approved_piece_asks_the_client_again_before_publishing(self):
        self.prender("instagram")
        pp = self.pieza("Texto original", medios=[self.jpg()])
        ApprovalAction.objects.create(post=pp.post, platform_post=pp, user=self.owner, action="resubmitted")
        pp.transition_to("pending_review")
        pp.save(update_fields=[*PlatformPost.TRANSITION_FIELDS, "updated_at"])
        fake, _ = self.correr()
        self.assertEqual(fake.llamadas, [])

    def test_old_approved_pieces_published_by_hand_do_not_trigger_warnings(self):
        self.prender("instagram")
        self.pieza("De hace semanas", proponer=timezone.now() - dt.timedelta(days=20), medios=[self.jpg()])
        mail.outbox.clear()
        self.correr()
        self.assertEqual(mail.outbox, [])


class ProveedorRealSimuladoTests(MetaBase):
    """The real InstagramProvider, with only the HTTP layer faked: what Meta would receive."""

    def correr_provider(self, **kw):
        from providers.instagram import InstagramProvider

        enviados = []

        def falso(self_, metodo, url, **k):
            enviados.append((metodo, url.rsplit("/", 1)[-1], k.get("json")))
            if metodo == "POST" and url.endswith("/media"):
                return _respuesta({"id": "contenedor1"})
            if metodo == "GET" and url.endswith("contenedor1"):
                return _respuesta({"status_code": "FINISHED"})
            if url.endswith("/media_publish"):
                return _respuesta({"id": "17999"})
            return _respuesta({"permalink": "https://www.instagram.com/reel/REAL123/"})

        with mock.patch("apps.publisher.engine._provider_and_access_token", return_value=(InstagramProvider({}), "tok")):
            with mock.patch.object(InstagramProvider, "_request", falso):
                resultado = PublicadorMeta().publicar(cuenta=self.ig_real, pieza_id="p1", **kw)
        return resultado, enviados

    def test_reel_payload(self):
        r, enviados = self.correr_provider(
            texto="Mi reel", urls=["https://x.example/m/r.mp4"], tipos=["video"], formato="reel"
        )
        crear = next(e for e in enviados if e[1] == "media")[2]
        self.assertEqual(crear, {"caption": "Mi reel", "media_type": "REELS", "video_url": "https://x.example/m/r.mp4"})
        self.assertEqual(r.url, "https://www.instagram.com/reel/REAL123/")  # the real permalink
        self.assertEqual(r.post_id, "17999")
        pasos = [e[1] for e in enviados]
        self.assertLess(pasos.index("contenedor1"), pasos.index("media_publish"))  # waits before publishing

    def test_story_image_and_video_payloads_have_no_caption(self):
        _, enviados = self.correr_provider(texto="no va", urls=["https://x/s.jpg"], tipos=["image"], formato="story")
        self.assertEqual(
            next(e for e in enviados if e[1] == "media")[2], {"media_type": "STORIES", "image_url": "https://x/s.jpg"}
        )
        _, enviados = self.correr_provider(texto="no va", urls=["https://x/s.mp4"], tipos=["video"], formato="story")
        self.assertEqual(
            next(e for e in enviados if e[1] == "media")[2], {"media_type": "STORIES", "video_url": "https://x/s.mp4"}
        )


class HistoriasVariasLaminasTests(MetaBase):
    """One piece = one group of stories: one story per lámina, in the order loaded."""

    def grupo(self, n=3):
        medios = [self.jpg(f"lamina{i}.jpg", ancho=1080, alto=1920) for i in range(n)]
        return self.pieza("Nota interna del grupo", medios=medios, extra={"post_type": "story"})

    def test_a_group_of_stories_passes_the_checks(self):
        self.assertEqual(motivo_manual_meta(self.grupo(), self.con_ig), "")

    def test_vertical_images_without_a_type_are_a_story_group_not_a_carousel(self):
        from apps.client_portal.meta import formato_instagram, medios_de_pieza

        pp = self.pieza("", medios=[self.jpg(f"v{i}.jpg", ancho=1080, alto=1920) for i in range(3)])
        self.assertEqual(formato_instagram(pp, medios_de_pieza(pp)), "story")
        cuadradas = self.pieza("", medios=[self.jpg(f"c{i}.jpg") for i in range(3)])
        self.assertEqual(formato_instagram(cuadradas, medios_de_pieza(cuadradas)), "carrusel")

    def test_notes_saying_sin_stickers_do_not_send_the_group_to_manual(self):
        pp = self.grupo()
        pp.post.internal_notes = "6 historias sin stickers. La 7 (manual, encuesta) va aparte."
        pp.post.save(update_fields=["internal_notes"])
        self.assertEqual(motivo_manual_meta(pp, self.con_ig), "")

    def test_one_lamina_with_a_problem_sends_the_whole_group_to_manual(self):
        pp = self.pieza(
            "",
            medios=[self.jpg("ok.jpg", ancho=1080, alto=1920), self.jpg("mala.jpg", ancho=1080, alto=1080)],
            extra={"post_type": "story"},
        )
        self.assertIn("mala.jpg", motivo_manual_meta(pp, self.con_ig))

    def test_publishes_one_story_per_lamina_in_order_without_caption(self):
        from apps.client_portal.meta import PublicadorMeta

        p = mock.Mock()
        ids = iter(["s1", "s2", "s3"])
        p.publish_post.side_effect = lambda tok, c: PublishResult(
            platform_post_id=next(ids), url="https://u/" + c.media_urls[0].rsplit("/", 1)[-1]
        )
        urls = [f"https://x/{n}.jpg" for n in ("a", "b", "c")]
        with mock.patch("apps.publisher.engine._provider_and_access_token", return_value=(p, "tok")):
            r = PublicadorMeta().publicar(
                cuenta=self.ig_real, pieza_id="g", texto="no va", urls=urls, tipos=["image"] * 3, formato="story"
            )
        enviados = [c.args[1] for c in p.publish_post.call_args_list]
        self.assertEqual([c.media_urls for c in enviados], [[u] for u in urls])
        self.assertTrue(all(c.post_type == PostType.STORY and c.text == "" for c in enviados))
        self.assertEqual([i["id"] for i in r.items], ["s1", "s2", "s3"])
        self.assertEqual(r.post_id, "s1,s2,s3")

    def test_stopping_half_way_keeps_what_was_published_and_never_retries(self):
        from apps.client_portal.meta import ParcialMetaError, PublicadorMeta

        p = mock.Mock()
        p.publish_post.side_effect = [
            PublishResult(platform_post_id="s1", url="https://u/1"),
            APIError("rechazado", status_code=400),
        ]
        with mock.patch("apps.publisher.engine._provider_and_access_token", return_value=(p, "tok")):
            with self.assertRaises(ParcialMetaError) as ctx:
                PublicadorMeta().publicar(
                    cuenta=self.ig_real,
                    pieza_id="g",
                    texto="",
                    urls=["https://x/a.jpg", "https://x/b.jpg", "https://x/c.jpg"],
                    tipos=["image"] * 3,
                    formato="story",
                )
        self.assertEqual([i["id"] for i in ctx.exception.publicadas], ["s1"])
        self.assertIn("1 de 3", str(ctx.exception))
        self.assertEqual(p.publish_post.call_count, 2)  # the third was never attempted

    def test_the_command_records_every_item_and_marks_a_partial_failure(self):
        from apps.client_portal.meta import ParcialMetaError

        self.prender("instagram")
        pp = self.grupo(2)
        mail.outbox.clear()
        fake = FakePublicador(error=ParcialMetaError("Se publicaron 1 de 2 historias", [{"id": "s1", "url": "https://u/1"}]))
        self.correr(fake)
        pp.refresh_from_db()
        self.assertEqual(pp.status, "failed")
        reg = pp.publicacion_meta
        self.assertEqual((reg.estado, reg.resultado_incierto, reg.formato), ("fallida", True, "story"))
        self.assertEqual(reg.items, [{"id": "s1", "url": "https://u/1"}])
        self.assertIn("Ya salieron", mail.outbox[0].body)
        self.assertIn("https://u/1", mail.outbox[0].body)


class RegistroDePublicacionTests(MetaBase):
    def test_a_published_piece_leaves_the_record(self):
        self.prender("instagram")
        pp = self.pieza("Mi reel", medios=[self.video()])
        antes = timezone.now()
        self.correr()
        reg = PublicacionMeta.objects.get(platform_post=pp)
        self.assertEqual((reg.estado, reg.formato, reg.cuenta), ("publicada", "reel", "Instagram real"))
        self.assertEqual(reg.post_url, "https://www.instagram.com/p/ABC/")
        self.assertGreaterEqual(reg.publicada_at, antes)
        self.assertEqual(reg.items[0]["id"], "17900000000000001")

    def test_the_record_as_the_api_serves_it(self):
        from apps.client_portal.registro import registro_de_publicacion

        self.prender("instagram")
        pp = self.pieza("Mi reel", medios=[self.video()])
        self.assertIsNone(registro_de_publicacion(pp))  # nothing tried yet
        self.correr()
        pp = PlatformPost.objects.get(id=pp.id)
        r = registro_de_publicacion(pp)
        self.assertEqual((r["estado"], r["formato"], r["cuenta"], r["red"]), ("publicada", "reel", "Instagram real", "instagram"))
        self.assertEqual(r["enlace"], "https://www.instagram.com/p/ABC/")
        self.assertTrue(r["publicada_at"].endswith("Z"))
        self.assertEqual(r["aprobada_por"], self.client_user.display_name)
        self.assertIsNotNone(r["aprobada_at"])
        self.assertEqual(r["error"], "")

    def test_a_failure_is_in_the_record_too(self):
        from apps.client_portal.registro import registro_de_publicacion

        self.prender("instagram")
        pp = self.pieza("Mi reel", medios=[self.video()])
        self.correr(FakePublicador(error=MetaError("Instagram rechazó el video")))
        r = registro_de_publicacion(PlatformPost.objects.get(id=pp.id))
        self.assertEqual((r["estado"], r["error"]), ("fallida", "Instagram rechazó el video"))
        self.assertIsNone(r["publicada_at"])
