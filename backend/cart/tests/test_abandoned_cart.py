"""
Tests for abandoned-cart recovery (cart/tasks.py), the re-notification policy
in CartView.post(), and the "last activity" bookkeeping in cart/signals.py.

notify() itself is patched in most tests (that is the seam); the end-to-end
tests at the bottom let it run to prove the event is actually routed to a
channel and that the seeded Persian template exists and renders.
"""

import importlib
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.apps import apps
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient

from cart.models import Cart, CartItem
from cart.services import merge_session_cart_into_user_cart
from cart.tasks import send_abandoned_cart_recovery_notifications
from cart.tests.test_cart import make_user, make_variant
from notifications.models import NotificationLog, NotificationTemplate

ABANDONED = NotificationTemplate.Event.ABANDONED_CART
NOTIFY = "notifications.services.notify"
CART_URL = "/api/cart/"


# ─── helpers ───────────────────────────────────────────────────────────────


def make_promo_user(
    email="shopper@example.com", promotions=True, first_name="", **kwargs
):
    user = make_user(email=email, **kwargs)
    user.profile.promotions = promotions
    user.profile.first_name = first_name
    user.profile.save(update_fields=["promotions", "first_name"])
    return user


def age(cart, hours):
    """Backdate a cart's last activity. update() because updated_at is auto_now."""
    Cart.objects.filter(pk=cart.pk).update(
        updated_at=timezone.now() - timedelta(hours=hours)
    )
    cart.refresh_from_db()
    return cart


def make_cart(user, variants, *, idle_hours=48):
    cart = Cart.objects.create(user=user)
    for variant in variants:
        CartItem.objects.create(cart=cart, variant=variant, quantity=1)
    # Items are created first: creating them counts as activity.
    return age(cart, idle_hours)


@pytest.fixture
def variants():
    return [
        make_variant(name="Lipstick", slug="lipstick", sku="AB-1"),
        make_variant(name="Mascara", slug="mascara", sku="AB-2"),
    ]


def run_task():
    return send_abandoned_cart_recovery_notifications()


# ─── Who gets notified ─────────────────────────────────────────────────────


@pytest.mark.django_db
class TestSelection:
    def test_idle_cart_with_items_is_notified_and_marked(self, variants, settings):
        settings.FRONTEND_URL = "https://shop.example.com"
        user = make_promo_user()
        cart = make_cart(user, variants)

        with patch(NOTIFY) as notify:
            result = run_task()

        notify.assert_called_once()
        args = notify.call_args.args
        assert args[0] == user
        assert args[1] == ABANDONED
        assert args[2] == {"item_count": 2, "cart_url": "https://shop.example.com/cart"}
        cart.refresh_from_db()
        assert cart.abandonment_notified_at is not None
        assert result == "Sent 1 abandoned-cart recovery notification(s)."

    def test_guest_session_cart_is_skipped(self, variants):
        cart = Cart.objects.create(session_key="guest-session-key")
        CartItem.objects.create(cart=cart, variant=variants[0], quantity=1)
        age(cart, 72)

        with patch(NOTIFY) as notify:
            result = run_task()

        notify.assert_not_called()
        cart.refresh_from_db()
        assert cart.abandonment_notified_at is None
        assert result == "Sent 0 abandoned-cart recovery notification(s)."

    def test_user_with_promotions_off_is_skipped(self, variants):
        cart = make_cart(make_promo_user(promotions=False), variants)

        with patch(NOTIFY) as notify:
            run_task()

        notify.assert_not_called()
        cart.refresh_from_db()
        assert cart.abandonment_notified_at is None

    def test_cart_not_yet_past_threshold_is_excluded(self, variants):
        cart = make_cart(make_promo_user(), variants, idle_hours=23)

        with patch(NOTIFY) as notify:
            run_task()

        notify.assert_not_called()
        cart.refresh_from_db()
        assert cart.abandonment_notified_at is None

    def test_threshold_comes_from_the_setting(self, variants, settings):
        make_cart(make_promo_user(), variants, idle_hours=30)

        settings.ABANDONED_CART_THRESHOLD_HOURS = 48
        with patch(NOTIFY) as notify:
            run_task()
        notify.assert_not_called()

        settings.ABANDONED_CART_THRESHOLD_HOURS = 24
        with patch(NOTIFY) as notify:
            run_task()
        notify.assert_called_once()

    def test_empty_cart_is_never_notified_whatever_its_age(self):
        cart = age(Cart.objects.create(user=make_promo_user()), 24 * 30)

        with patch(NOTIFY) as notify:
            run_task()

        notify.assert_not_called()
        cart.refresh_from_db()
        assert cart.abandonment_notified_at is None

    def test_cart_emptied_after_having_items_is_not_notified(self, variants):
        cart = make_cart(make_promo_user(), variants)
        cart.clear()
        age(cart, 48)

        with patch(NOTIFY) as notify:
            run_task()

        notify.assert_not_called()

    def test_inactive_user_is_skipped(self, variants):
        user = make_promo_user()
        user.is_active = False
        user.save(update_fields=["is_active"])
        make_cart(user, variants)

        with patch(NOTIFY) as notify:
            run_task()

        notify.assert_not_called()

    def test_account_without_email_is_skipped_and_left_unmarked(self, variants):
        """Email is this event's only channel; phone-only accounts have none."""
        user = make_promo_user(email="temp@example.com")
        type(user).objects.filter(pk=user.pk).update(
            email=None, phone_number="09121234567"
        )
        cart = make_cart(user, variants)

        with patch(NOTIFY) as notify:
            run_task()

        notify.assert_not_called()
        cart.refresh_from_db()
        assert cart.abandonment_notified_at is None

    def test_each_eligible_cart_is_notified_once_in_one_run(self, variants):
        make_cart(make_promo_user("a@example.com"), variants)
        make_cart(make_promo_user("b@example.com"), variants[:1])

        with patch(NOTIFY) as notify:
            result = run_task()

        assert notify.call_count == 2
        assert result == "Sent 2 abandoned-cart recovery notification(s)."


# ─── De-duplication and the re-notification policy ─────────────────────────


@pytest.mark.django_db
class TestDeduplication:
    def test_already_notified_cart_is_excluded_from_a_second_run(self, variants):
        make_cart(make_promo_user(), variants)

        with patch(NOTIFY) as notify:
            run_task()
            run_task()

        assert notify.call_count == 1

    def test_new_item_rearms_the_cart_and_the_next_run_notifies_again(self, variants):
        """The exact scenario from the task: notify, add a NEW item, re-notify."""
        user = make_promo_user()
        cart = make_cart(user, variants[:1])
        client = APIClient()
        client.force_authenticate(user)

        with patch(NOTIFY) as notify:
            run_task()
            assert notify.call_count == 1
            cart.refresh_from_db()
            assert cart.abandonment_notified_at is not None

            # Same abandonment: still not re-notified.
            age(cart, 72)
            run_task()
            assert notify.call_count == 1

            # A NEW product goes in through the real add-to-cart handler.
            res = client.post(CART_URL, {"variant_id": variants[1].id, "quantity": 1})
            assert res.status_code == 201
            cart.refresh_from_db()
            assert cart.abandonment_notified_at is None

            # Not idle yet, so nothing is sent...
            run_task()
            assert notify.call_count == 1

            # ...until the cart has genuinely been abandoned again.
            age(cart, 48)
            run_task()
            assert notify.call_count == 2

        cart.refresh_from_db()
        assert cart.abandonment_notified_at is not None

    def test_bumping_an_existing_lines_quantity_does_not_rearm(self, variants):
        user = make_promo_user()
        cart = make_cart(user, variants[:1])
        Cart.objects.filter(pk=cart.pk).update(abandonment_notified_at=timezone.now())
        client = APIClient()
        client.force_authenticate(user)

        res = client.post(CART_URL, {"variant_id": variants[0].id, "quantity": 2})

        assert res.status_code == 200
        cart.refresh_from_db()
        assert cart.abandonment_notified_at is not None

    def test_merging_a_guest_cart_with_new_items_rearms_the_cart(self, variants):
        user = make_promo_user()
        cart = make_cart(user, variants[:1])
        Cart.objects.filter(pk=cart.pk).update(abandonment_notified_at=timezone.now())

        request = RequestFactory().get(CART_URL)
        SessionMiddleware(lambda r: None).process_request(request)
        request.session.save()
        guest = Cart.objects.create(session_key=request.session.session_key)
        CartItem.objects.create(cart=guest, variant=variants[1], quantity=1)

        merge_session_cart_into_user_cart(request, user)

        cart.refresh_from_db()
        assert cart.abandonment_notified_at is None

    def test_overlapping_run_cannot_double_send(self, variants):
        """A second worker that already loaded the candidate must not send again."""
        make_cart(make_promo_user(), variants)

        real_notify_calls = []

        def second_run_while_notifying(*args, **kwargs):
            real_notify_calls.append(args)
            if len(real_notify_calls) == 1:
                run_task()  # a concurrent run that sees the cart already claimed

        with patch(NOTIFY, side_effect=second_run_while_notifying):
            run_task()

        assert len(real_notify_calls) == 1


# ─── "Idle" means no activity, including item edits ────────────────────────


@pytest.mark.django_db
class TestLastActivity:
    def test_item_changes_bump_cart_updated_at(self, variants):
        user = make_promo_user()
        cart = make_cart(user, variants[:1])
        item = cart.items.get()

        item.quantity = 3
        item.save()
        cart.refresh_from_db()
        assert cart.updated_at > timezone.now() - timedelta(minutes=1)

        age(cart, 48)
        CartItem.objects.create(cart=cart, variant=variants[1], quantity=1)
        cart.refresh_from_db()
        assert cart.updated_at > timezone.now() - timedelta(minutes=1)

        age(cart, 48)
        item.delete()
        cart.refresh_from_db()
        assert cart.updated_at > timezone.now() - timedelta(minutes=1)

    def test_a_shopper_actively_editing_an_old_cart_is_not_messaged(self, variants):
        """Cart row created days ago, item edited just now: not abandoned."""
        user = make_promo_user()
        cart = make_cart(user, variants[:1], idle_hours=24 * 5)
        client = APIClient()
        client.force_authenticate(user)
        item = cart.items.get()

        res = client.patch(f"{CART_URL}item/{item.id}/", {"quantity": 2})
        assert res.status_code == 200

        with patch(NOTIFY) as notify:
            run_task()
        notify.assert_not_called()


# ─── Through the real notify(): routing, template, log ─────────────────────


@pytest.mark.django_db
class TestEndToEnd:
    def test_opted_in_user_gets_a_queued_persian_email(
        self, variants, settings, run_email_tasks, mailoutbox
    ):
        settings.FRONTEND_URL = "https://shop.example.com"
        user = make_promo_user(first_name="سارا")
        make_cart(user, variants)

        run_task()

        logs = NotificationLog.objects.filter(user=user, event=ABANDONED)
        assert logs.filter(
            channel=NotificationTemplate.Channel.EMAIL,
            status=NotificationLog.Status.QUEUED,
            recipient=user.email,
        ).exists()
        assert len(mailoutbox) == 1
        mail = mailoutbox[0]
        assert mail.to == [user.email]
        assert "سارا عزیز" in mail.body
        assert "2 کالا" in mail.body
        assert "https://shop.example.com/cart" in mail.body

    def test_opted_out_user_gets_nothing_logged(self, variants):
        user = make_promo_user(promotions=False)
        make_cart(user, variants)

        run_task()

        assert not NotificationLog.objects.filter(event=ABANDONED).exists()

    def test_seeded_template_is_persian_and_renders_every_placeholder(self):
        template = NotificationTemplate.objects.get(
            channel=NotificationTemplate.Channel.EMAIL, event=ABANDONED
        )
        body = template.render(
            {
                "customer_name": "سارا",
                "item_count": 3,
                "cart_url": "https://shop.example.com/cart",
            }
        )

        assert template.is_active
        assert "سارا عزیز" in body
        assert "3 کالا" in body
        assert "https://shop.example.com/cart" in body
        assert "{" not in body and "}" not in body
        assert template.render_subject({}) == template.subject != ""


# ─── Daily schedule seeding ────────────────────────────────────────────────


@pytest.mark.django_db
class TestPeriodicTaskSeeding:
    def test_seed_registers_one_daily_task_and_is_idempotent(self):
        migration = importlib.import_module(
            "cart.migrations.0009_seed_abandoned_cart_task"
        )
        PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

        migration.seed_periodic_task(apps, None)
        migration.seed_periodic_task(apps, None)

        task = PeriodicTask.objects.get(task=migration.TASK)
        assert task.crontab.hour == "10" and task.crontab.minute == "0"
        assert task.crontab.day_of_week == "*"  # every day, not more often
        assert str(task.crontab.timezone) == "Asia/Tehran"
        assert task.enabled

    def test_the_seeded_task_name_is_a_real_registered_celery_task(self):
        from core.celery import app

        migration = importlib.import_module(
            "cart.migrations.0009_seed_abandoned_cart_task"
        )
        assert migration.TASK in app.tasks
