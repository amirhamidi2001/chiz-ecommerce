import subprocess
from importlib import import_module
from unittest import mock

import pytest
from django.apps import apps
from django_celery_beat.models import PeriodicTask

from core.celery import app
from core.tasks import backup_database


def completed(returncode, stdout="", stderr=""):
    return subprocess.CompletedProcess(["/backup-db.sh"], returncode, stdout, stderr)


def test_returns_the_script_output_on_success():
    with mock.patch(
        "core.tasks.subprocess.run", return_value=completed(0, "Backup created")
    ) as run:
        assert backup_database() == "Backup created"
    run.assert_called_once_with(
        ["/backup-db.sh"], capture_output=True, text=True, timeout=600
    )


def test_raises_on_a_non_zero_exit_code():
    with mock.patch(
        "core.tasks.subprocess.run", return_value=completed(1, stderr="no disk space")
    ):
        with pytest.raises(RuntimeError, match="no disk space"):
            backup_database()


def test_is_routed_to_the_backup_queue():
    route = app.amqp.router.route({}, "core.tasks.backup_database")
    assert route["queue"].name == "backup"


@pytest.mark.django_db
def test_is_scheduled_daily_at_3am_tehran():
    # Seed here: transactional tests elsewhere flush the rows the migration created.
    seed = import_module("core.migrations.0001_seed_backup_database_task")
    seed.seed_periodic_task(apps, None)
    crontab = PeriodicTask.objects.get(task="core.tasks.backup_database").crontab
    assert (crontab.hour, crontab.minute, str(crontab.timezone)) == (
        "3",
        "0",
        "Asia/Tehran",
    )


def test_a_failed_backup_is_sent_to_sentry_and_still_raises():
    with mock.patch(
        "core.tasks.subprocess.run", return_value=completed(1, stderr="no disk space")
    ), mock.patch("core.tasks.sentry_sdk.capture_exception") as capture:
        with pytest.raises(RuntimeError, match="no disk space"):
            backup_database()

    [call] = capture.call_args_list
    assert isinstance(call.args[0], RuntimeError)
    assert "no disk space" in str(call.args[0])
    assert call.kwargs == {"tags": {"task": "backup_database"}}


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError("/backup-db.sh"),
        subprocess.TimeoutExpired("/backup-db.sh", 600),
    ],
)
def test_a_backup_that_cannot_run_or_times_out_is_also_sent_to_sentry(failure):
    with mock.patch("core.tasks.subprocess.run", side_effect=failure), mock.patch(
        "core.tasks.sentry_sdk.capture_exception"
    ) as capture:
        with pytest.raises(type(failure)):
            backup_database()
    assert capture.call_args.args[0] is failure


def test_a_successful_backup_sends_nothing_to_sentry():
    with mock.patch(
        "core.tasks.subprocess.run", return_value=completed(0, "ok")
    ), mock.patch("core.tasks.sentry_sdk.capture_exception") as capture:
        backup_database()
    capture.assert_not_called()
