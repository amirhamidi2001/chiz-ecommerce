"""
Seed the Persian email template for the abandoned-cart recovery notification
(Event.ABANDONED_CART, sent by cart.tasks.send_abandoned_cart_recovery_notifications).

Email only: notify() routes promotion-flavoured events (back-in-stock,
price-drop, abandoned-cart) to email, so an SMS template would never be used.

Same conventions and placeholder contract as 0002/0004: ``{customer_name}`` is
filled in by notify(); ``{item_count}`` and ``{cart_url}`` come from the task.
get_or_create: never overwrites staff edits; reverse is a no-op.
"""

from django.db import migrations

EMAIL = "email"

# (channel, event, subject, body)
SEED_TEMPLATES = [
    (
        EMAIL,
        "abandoned_cart",
        "کالاهای سبد خرید شما منتظرتان هستند",
        "{customer_name} عزیز،\n\n"
        "{item_count} کالا در سبد خرید شما باقی مانده است. "
        "برای تکمیل خرید می‌توانید از لینک زیر استفاده کنید:\n{cart_url}\n\n"
        "موجودی و قیمت کالاها ممکن است تغییر کند؛ پیشنهاد می‌کنیم زودتر اقدام کنید.",
    ),
]


def seed_templates(apps, schema_editor):
    NotificationTemplate = apps.get_model("notifications", "NotificationTemplate")
    for channel, event, subject, body in SEED_TEMPLATES:
        NotificationTemplate.objects.get_or_create(
            channel=channel,
            event=event,
            defaults={"subject": subject, "body": body, "is_active": True},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("notifications", "0008_alter_notificationtemplate_event"),
    ]

    operations = [
        migrations.RunPython(seed_templates, migrations.RunPython.noop),
    ]
