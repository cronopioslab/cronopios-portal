"""End-to-end flow, once per client space, with Meta SIMULATED (nothing can reach a real
account):

  draft loaded through the API -> Jessica approves -> ONE e-mail to the client with the
  portal link -> the client accepts in the portal -> it is published by itself on the real
  account -> the record is readable through the API;
  and: the client asks for changes -> Jessica gets an e-mail even if the piece has no
  author (loaded with an API key) -> nothing is published.
"""

import datetime as dt
import json
from io import StringIO
from unittest import mock

from background_task.models import Task
from background_task.tasks import tasks
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.api_keys import services as key_services
from apps.approvals.services import approve_post, submit_for_review
from apps.client_portal.models import ConexionMeta, MagicLinkToken
from apps.client_portal.tasks import TASK_NAME
from apps.client_portal.test_meta import CMD, FakePublicador
from apps.composer.models import Post
from apps.media_library.models import MediaAsset
from apps.members.models import OrgMembership, WorkspaceMembership
from apps.organizations.models import Organization
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace

ESPACIOS = ["Initium", "Cronopios", "Dento Decodificacion", "Jessica Cro"]
JESSICA = "cronopioslab@gmail.com"


class _Secure(Client):
    def generic(self, method, path, *args, **kwargs):
        kwargs["secure"] = True
        return super().generic(method, path, *args, **kwargs)


class FlujoCompletoTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Cronopios Lab")
        self.jessica = User.objects.create_user(email=JESSICA, password="x", tos_accepted_at=timezone.now())
        OrgMembership.objects.get_or_create(user=self.jessica, organization=self.org, defaults={"org_role": "owner"})

    def espacio(self, nombre):
        ws = Workspace.objects.create(
            organization=self.org, name=nombre, approval_workflow_mode="required_internal_and_client"
        )
        WorkspaceMembership.objects.create(user=self.jessica, workspace=ws, workspace_role="owner")
        cliente = User.objects.create_user(email=f"cliente-{ws.id.hex[:6]}@example.com", password=None)
        WorkspaceMembership.objects.create(user=cliente, workspace=ws, workspace_role="client")
        validacion = SocialAccount.objects.create(
            workspace=ws,
            platform="instagram",
            account_platform_id=SocialAccount.VALIDATION_PLACEHOLDER_PREFIX + "instagram",
            account_name="Instagram (validación)",
        )
        real = SocialAccount.objects.create(
            workspace=ws,
            platform="instagram",
            account_platform_id="1784" + ws.id.hex[:10],
            account_name=f"{nombre} real",
            account_handle=f"{nombre.split()[0].lower()}.real",
            oauth_access_token="token-de-prueba",
            connection_status="connected",
        )
        ConexionMeta.objects.create(workspace=ws, red="instagram", cuenta_real=real, auto_publicar=True)
        # The key is issued to a team user but loads pieces with NO author on purpose.
        key = key_services.issue_api_key(
            workspace=ws, social_accounts=[validacion], issued_by=self.jessica, name="claude", permissions=["create_posts"]
        )
        api = _Secure(HTTP_AUTHORIZATION=f"Bearer {key.plaintext_token}")
        return ws, cliente, validacion, real, api

    def borrador(self, ws, validacion, api, caption, tipo=None):
        asset = MediaAsset.objects.create(
            organization=self.org,
            workspace=ws,
            file=SimpleUploadedFile(f"{caption}.jpg", b"x", content_type="image/jpeg"),
            filename=f"{caption}.jpg",
            media_type="image",
            mime_type="image/jpeg",
            file_size=1000,
            width=1080,
            height=1350,
        )
        cuerpo = {
            "social_account_id": str(validacion.id),
            "caption": caption,
            "media_asset_ids": [str(asset.id)],
            "proposed_publish_at": (timezone.now() - dt.timedelta(minutes=10)).isoformat(),
        }
        if tipo:
            cuerpo["post_type"] = tipo
        r = api.post("/api/v1/posts/", data=json.dumps(cuerpo), content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        post = Post.objects.get(id=r.json()["id"])
        Post.objects.filter(id=post.id).update(author=None)  # loaded with a key: no author
        post.refresh_from_db()
        return post

    def jessica_aprueba(self, post, ws):
        submit_for_review(post, self.jessica, ws)
        approve_post(post, self.jessica, ws)

    def portal(self, ws, cliente):
        token = MagicLinkToken.objects.filter(user=cliente, workspace=ws).latest("created_at")
        browser = Client()
        browser.post(f"/portal/{token.token}/")
        return browser

    def correr_cola(self):
        # What the worker does: run every due task (the 15-minute wait is skipped).
        # ONLY the review e-mail: other queued jobs (inbox, analytics) would call Instagram.
        Task.objects.exclude(task_name=TASK_NAME).delete()
        Task.objects.update(run_at=timezone.now() - dt.timedelta(seconds=1))
        while Task.objects.filter(run_at__lte=timezone.now(), failed_at__isnull=True).exists():
            if not tasks.run_next_task():
                break

    def test_the_whole_flow_in_every_space(self):
        for nombre in ESPACIOS:
            with self.subTest(espacio=nombre):
                ws, cliente, validacion, real, api = self.espacio(nombre)

                # 1-2. Draft through the API, Jessica approves everything together.
                aceptada = self.borrador(ws, validacion, api, f"{nombre} aceptada")
                con_cambios = self.borrador(ws, validacion, api, f"{nombre} con cambios")
                mail.outbox.clear()
                self.jessica_aprueba(aceptada, ws)
                self.jessica_aprueba(con_cambios, ws)
                self.assertEqual(aceptada.platform_posts.get().status, "pending_client")

                # 3. ONE e-mail to the client, with the portal link and the two pieces.
                self.correr_cola()
                para_cliente = [m for m in mail.outbox if m.to == [cliente.email]]
                self.assertEqual(len(para_cliente), 1, [m.subject for m in mail.outbox])
                self.assertIn("2 piezas para revisar", para_cliente[0].subject)
                self.assertIn("/portal/", para_cliente[0].body)

                # 4. The client accepts one and asks for changes on the other, in the portal.
                browser = self.portal(ws, cliente)
                r = browser.post(f"/portal/approvals/{aceptada.id}/approve/", {"comment": ""})
                self.assertIn(r.status_code, (200, 302))
                mail.outbox.clear()
                r = browser.post(f"/portal/approvals/{con_cambios.id}/request-changes/", {"comment": "Cambia el primer párrafo"})
                self.assertIn(r.status_code, (200, 302))

                # 5. Changes requested: Jessica gets the e-mail although the piece has no author.
                avisos = [m for m in mail.outbox if "pidió cambios" in m.subject]
                self.assertEqual(len(avisos), 1, [m.subject for m in mail.outbox])
                self.assertEqual(avisos[0].to, [JESSICA])
                self.assertIn("Cambia el primer párrafo", avisos[0].body)
                self.assertEqual(con_cambios.platform_posts.get().status, "changes_requested")

                # 6. The accepted piece is published by itself, on the REAL account; the other never.
                fake = FakePublicador()
                with mock.patch(CMD, return_value=fake):
                    call_command("publicar_meta", stdout=StringIO())
                self.assertEqual(len(fake.llamadas), 1)
                self.assertEqual(fake.llamadas[0]["cuenta"], real)
                self.assertIn("aceptada", fake.llamadas[0]["texto"])
                self.assertEqual(aceptada.platform_posts.get().status, "published")
                self.assertEqual(con_cambios.platform_posts.get().status, "changes_requested")

                # 7. The record, readable through the API.
                key_api = api.get(f"/api/v1/posts/{aceptada.id}")
                self.assertEqual(key_api.status_code, 200, key_api.content)
                pub = key_api.json()["platform_posts"][0]["publicacion"]
                self.assertEqual(pub["estado"], "publicada")
                self.assertEqual(pub["cuenta"], real.account_handle)
                self.assertEqual(pub["formato"], "imagen")
                self.assertTrue(pub["enlace"].startswith("https://www.instagram.com/"))
                self.assertTrue(pub["publicada_at"].endswith("Z"))
                self.assertEqual(pub["aprobada_por"], cliente.display_name)
                self.assertIsNone(api.get(f"/api/v1/posts/{con_cambios.id}").json()["platform_posts"][0]["publicacion"])

    def test_a_piece_the_client_never_approved_is_never_published(self):
        ws, cliente, validacion, real, api = self.espacio("Initium")
        post = self.borrador(ws, validacion, api, "solo Jessica")
        self.jessica_aprueba(post, ws)  # pending the client: Jessica's approval alone is not enough
        fake = FakePublicador()
        with mock.patch(CMD, return_value=fake):
            call_command("publicar_meta", stdout=StringIO())
        self.assertEqual(fake.llamadas, [])
