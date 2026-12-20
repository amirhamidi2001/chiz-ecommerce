from django.db import migrations

TASK = "cart.tasks.send_abandoned_cart_recovery_notifications"


def seed_periodic_task(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    # Once a day, mid-morning Iran time: a marketing email should land at a
    # reasonable hour, and more than one run a day would risk feeling naggy.
    daily = CrontabSchedule.objects.get_or_create(
        minute="0",
        hour="10",
        day_of_week="*",
        day_of_month="*",
        month_of_year="*",
        timezone="Asia/Tehran",
    )[0]
    PeriodicTask.objects.get_or_create(
        name="Send abandoned cart recovery notifications",
        task=TASK,
        # A run still queued after 6 hours (worker down) is dropped rather than
        # delivering the morning email in the evening.
        defaults={"crontab": daily, "expire_seconds": 6 * 60 * 60},
    )


def unseed_periodic_task(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(task=TASK).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("django_celery_beat", "0019_alter_periodictasks_options"),
        ("cart", "0008_cart_abandonment_notified_at"),
    ]

    operations = [
        migrations.RunPython(seed_periodic_task, unseed_periodic_task),
    ]
