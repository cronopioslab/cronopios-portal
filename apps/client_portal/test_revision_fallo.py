"""A failed review email is retried and reported, never lost in silence."""

from unittest import mock

from background_task.models import Task
from django.core import mail
from django.core.cache import cache

from apps.client_portal.models import MagicLinkToken
from apps.client_portal.services import send_review_email
from apps.client_portal.tasks import TASK_NAME, send_client_review_email
from apps.client_portal.test_cronopios import CronopiosPortalBase
from apps.composer.services import create_post

SEND = "apps.client_portal.services.send_or_raise"


class RevisionFalloTests(CronopiosPortalBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        account = self.workspace.social_accounts.create(
            platform="instagram", account_platform_id="validacion:instagram", account_name="Instagram (validación)"
        )
        post = create_post(workspace=self.workspace, social_account=account, caption="Uno", author=self.owner)
        post = post[0] if isinstance(post, tuple) else post
        post.platform_posts.update(status="pending_client")

    def correr_tarea(self):
        # The function body, without going through the queue.
        send_client_review_email.task_function(str(self.workspace.id), str(self.client_user.id))

    def test_a_failed_send_raises_so_the_queue_retries_it(self):
        with mock.patch(SEND, side_effect=RuntimeError("SMTP caído")):
            with self.assertRaises(RuntimeError):
                self.correr_tarea()

    def test_a_failed_send_warns_the_owners_once_an_hour(self):
        mail.outbox.clear()
        with mock.patch(SEND, side_effect=RuntimeError("SMTP caído")):
            for _ in range(3):
                with self.assertRaises(RuntimeError):
                    self.correr_tarea()
        avisos = [m for m in mail.outbox if "No salió el correo de revisión" in m.subject]
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0].to, ["owner@example.com"])
        self.assertIn("SMTP caído", avisos[0].body)
        self.assertIn("Se reintenta solo", avisos[0].body)

    def test_the_alert_failing_does_not_hide_the_original_error(self):
        with mock.patch(SEND, side_effect=RuntimeError("SMTP caído")):
            with mock.patch("django.core.mail.EmailMessage.send", side_effect=OSError("también caído")):
                with self.assertRaises(RuntimeError):
                    self.correr_tarea()

    def test_a_failed_send_does_not_leave_a_new_link_behind(self):
        with mock.patch(SEND, side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                self.correr_tarea()
        self.assertFalse(MagicLinkToken.objects.filter(user=self.client_user).exists())

    def test_the_direct_call_still_returns_false_by_default(self):
        with mock.patch(SEND, side_effect=RuntimeError("x")):
            self.assertFalse(send_review_email(self.workspace, self.client_user))

    def test_a_good_send_sends_one_email_and_no_alert(self):
        mail.outbox.clear()
        self.correr_tarea()
        self.assertEqual([m.subject for m in mail.outbox], ["Cliente: 1 pieza para revisar"])

    def test_the_task_is_kept_and_rescheduled_by_the_queue_when_it_raises(self):
        from background_task.tasks import tasks

        Task.objects.all().delete()  # only this task is in the queue
        send_client_review_email(str(self.workspace.id), str(self.client_user.id), schedule=1)
        import time

        time.sleep(1.2)
        with mock.patch(SEND, side_effect=RuntimeError("SMTP caído")):
            tasks.run_next_task()
        tarea = Task.objects.get(task_name=TASK_NAME)
        self.assertEqual(tarea.attempts, 1)
        self.assertIn("SMTP caído", tarea.last_error)
        self.assertIsNone(tarea.failed_at)
