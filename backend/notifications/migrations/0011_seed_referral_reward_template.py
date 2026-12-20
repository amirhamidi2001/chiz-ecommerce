"""
Seed the Persian email template for the referral reward notification
(Event.REFERRAL_REWARD, sent to the referrer when someone signs up with their
referral code — accounts.services.referrals / RegisterView).

Placeholders: ``{customer_name}`` (the referrer; filled in by notify()),
``{referred_user_name}`` and ``{coupon_code}`` (from the caller).
get_or_create: never overwrites staff edits; reverse is a no-op.
"""

from django.db import migrations

EMAIL = "email"

# (channel, event, subject, body)
SEED_TEMPLATES = [
    (
        EMAIL,
        "referral_reward",
        "هدیهٔ دعوت از دوستان شما",
        "{customer_name} عزیز،\n\n"
        "{referred_user_name} با دعوت شما در فروشگاه ما ثبت‌نام کرد. "
        "به پاس این اعتماد، یک کد تخفیف اختصاصی برای شما ساخته‌ایم:\n\n"
        "{coupon_code}\n\n"
        "این کد فقط برای حساب شما معتبر است و یک‌بار قابل استفاده است. "
        "از همراهی شما سپاسگزاریم.",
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
        ("notifications", "0010_alter_notificationtemplate_event"),
    ]

    operations = [
        migrations.RunPython(seed_templates, migrations.RunPython.noop),
    ]
