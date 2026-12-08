"""Cronopios API changes: ``post_type`` (reel / story), images always JPG, and the
publication record served with each piece."""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.api_keys import services
from apps.client_portal.models import PublicacionMeta
from apps.composer.models import Post
from apps.media_library.models import MediaAsset
from apps.members.models import OrgMembership, WorkspaceMembership
from apps.organizations.models import Organization
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace


class _Secure(Client):
    def generic(self, method, path, *args, **kwargs):
        kwargs["secure"] = True
        return super().generic(method, path, *args, **kwargs)


@pytest.fixture
def ctx(db):
    org = Organization.objects.create(name="Cronopios")
    ws = Workspace.objects.create(organization=org, name="Cliente")
    user = User.objects.create_user(email="j@example.com", password="x", tos_accepted_at=timezone.now())
    OrgMembership.objects.get_or_create(user=user, organization=org, defaults={"org_role": "owner"})
    WorkspaceMembership.objects.create(user=user, workspace=ws, workspace_role="owner")
    ig = SocialAccount.objects.create(
        workspace=ws,
        platform="instagram",
        account_platform_id=SocialAccount.VALIDATION_PLACEHOLDER_PREFIX + "instagram",
        account_name="Instagram (validación)",
    )
    key = services.issue_api_key(
        workspace=ws, social_accounts=[ig], issued_by=user, name="k", permissions=["create_posts", "upload_media"]
    )
    client = _Secure(HTTP_AUTHORIZATION=f"Bearer {key.plaintext_token}")

    def asset(nombre, mime):
        return MediaAsset.objects.create(
            organization=org,
            workspace=ws,
            file=SimpleUploadedFile(nombre, b"x", content_type=mime),
            filename=nombre,
            media_type="image",
            mime_type=mime,
            file_size=1000,
            width=1080,
            height=1920,
        )

    return {"ws": ws, "ig": ig, "client": client, "asset": asset}


def _crear(c, **extra):
    body = {"social_account_id": str(c["ig"].id), "caption": "x", **extra}
    return c["client"].post("/api/v1/posts/", data=json.dumps(body), content_type="application/json")


def test_a_png_is_rejected_with_a_clear_message_and_nothing_is_created(ctx):
    png = ctx["asset"]("logo.png", "image/png")
    r = _crear(ctx, media_asset_ids=[str(png.id)])
    assert r.status_code == 422
    assert "JPG" in r.json()["detail"] and "logo.png" in r.json()["detail"]
    assert Post.objects.count() == 0


def test_a_jpg_is_accepted(ctx):
    jpg = ctx["asset"]("foto.jpg", "image/jpeg")
    assert _crear(ctx, media_asset_ids=[str(jpg.id)]).status_code == 201


def test_a_png_cannot_be_swapped_in_with_patch(ctx):
    jpg = ctx["asset"]("foto.jpg", "image/jpeg")
    post_id = _crear(ctx, media_asset_ids=[str(jpg.id)]).json()["id"]
    png = ctx["asset"]("otro.png", "image/png")
    r = ctx["client"].patch(
        f"/api/v1/posts/{post_id}", data=json.dumps({"media_asset_ids": [str(png.id)]}), content_type="application/json"
    )
    assert r.status_code == 422 and "JPG" in r.json()["detail"]


def test_post_type_is_stored_for_the_publisher_and_can_be_changed(ctx):
    jpg = ctx["asset"]("foto.jpg", "image/jpeg")
    r = _crear(ctx, media_asset_ids=[str(jpg.id)], post_type="story")
    assert r.status_code == 201
    pp = Post.objects.get().platform_posts.get()
    assert pp.platform_extra["post_type"] == "story"
    post_id = r.json()["id"]
    r = ctx["client"].patch(
        f"/api/v1/posts/{post_id}", data=json.dumps({"post_type": "post"}), content_type="application/json"
    )
    assert r.status_code == 200
    pp.refresh_from_db()
    assert "post_type" not in pp.platform_extra


def test_an_unknown_post_type_is_rejected(ctx):
    assert _crear(ctx, post_type="tiktok").status_code == 422


def test_the_publication_record_is_in_the_post_read(ctx):
    post_id = _crear(ctx).json()["id"]
    pp = Post.objects.get(id=post_id).platform_posts.get()
    assert ctx["client"].get(f"/api/v1/posts/{post_id}").json()["platform_posts"][0]["publicacion"] is None
    PublicacionMeta.objects.create(
        platform_post=pp,
        estado="publicada",
        post_id="179",
        post_url="https://www.instagram.com/reel/XYZ/",
        formato="reel",
        cuenta="cronopios.labs",
        publicada_at=timezone.now(),
        items=[{"id": "179", "url": "https://www.instagram.com/reel/XYZ/"}],
    )
    pub = ctx["client"].get(f"/api/v1/posts/{post_id}").json()["platform_posts"][0]["publicacion"]
    assert (pub["estado"], pub["formato"], pub["cuenta"]) == ("publicada", "reel", "cronopios.labs")
    assert pub["enlace"] == "https://www.instagram.com/reel/XYZ/"
    assert pub["publicada_at"].endswith("Z")


def _cuenta_y_llave(ctx, plataforma):
    cuenta = SocialAccount.objects.create(
        workspace=ctx["ws"],
        platform=plataforma,
        account_platform_id=SocialAccount.VALIDATION_PLACEHOLDER_PREFIX + plataforma,
        account_name=f"{plataforma} (validación)",
    )
    user = User.objects.get(email="j@example.com")
    key = services.issue_api_key(
        workspace=ctx["ws"], social_accounts=[cuenta], issued_by=user, name=plataforma, permissions=["create_posts"]
    )
    return cuenta, _Secure(HTTP_AUTHORIZATION=f"Bearer {key.plaintext_token}")


def test_linkedin_also_requires_jpg(ctx):
    cuenta, client = _cuenta_y_llave(ctx, "linkedin_company")
    png = ctx["asset"]("logo.png", "image/png")
    body = {"social_account_id": str(cuenta.id), "caption": "x", "media_asset_ids": [str(png.id)]}
    r = client.post("/api/v1/posts/", data=json.dumps(body), content_type="application/json")
    assert r.status_code == 422 and "JPG" in r.json()["detail"]
    jpg = ctx["asset"]("foto.jpg", "image/jpeg")
    body["media_asset_ids"] = [str(jpg.id)]
    assert client.post("/api/v1/posts/", data=json.dumps(body), content_type="application/json").status_code == 201


def test_the_blog_does_not_require_jpg(ctx):
    cuenta, client = _cuenta_y_llave(ctx, "devto")
    png = ctx["asset"]("diagrama.png", "image/png")
    body = {"social_account_id": str(cuenta.id), "caption": "x", "media_asset_ids": [str(png.id)]}
    assert client.post("/api/v1/posts/", data=json.dumps(body), content_type="application/json").status_code == 201
