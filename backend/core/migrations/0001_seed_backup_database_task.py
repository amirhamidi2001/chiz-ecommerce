from django.db import migrations

TASK = "core.tasks.backup_database"


def seed_periodic_task(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    # 03:00 Iran time, stated explicitly rather than left to the model's default.
    nightly, _ = CrontabSchedule.objects.get_or_create(
        minute="0",
        hour="3",
        day_of_week="*",
        day_of_month="*",
        month_of_year="*",
        timezone="Asia/Tehran",
    )
    PeriodicTask.objects.get_or_create(
        name="Back up the database",
        task=TASK,
        # A run still queued after 6 hours (worker down) is dropped, not piled up.
        defaults={"crontab": nightly, "expire_seconds": 6 * 60 * 60},
    )


def unseed_periodic_task(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(task=TASK).delete()


class Migration(migrations.Migration):

    dependencies = [("django_celery_beat", "0019_alter_periodictasks_options")]

    operations = [migrations.RunPython(seed_periodic_task, unseed_periodic_task)]
