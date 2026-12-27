import os
import shutil
import time
from datetime import timedelta

import pytest
from accounts.models import User
from core import health
from core.management.commands import watch_service
from core.middleware import visitor_address
from django.core import mail
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.db import DatabaseError
from django.http import HttpResponse
from django.utils import timezone
from uploads import reasons
from uploads.models import Upload

HOUR = 3600


@pytest.fixture
def well(db, settings, monkeypatch):
    """A service with nothing wrong, and an owner to write to."""
    settings.ALERT_EMAIL = "keeper@example.com"
    User.objects.create_user("first@example.com", date_joined=timezone.now() - timedelta(days=9))
    monkeypatch.setattr(shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(100, 50, 50))
    health.beat()
    did("backup")


def did(name, seconds_ago=0):
    path = health.status_file(name)
    path.touch()
    os.utime(path, (time.time() - seconds_ago,) * 2)


def upload(shop, minutes_ago=0, **values):
    made = Upload.objects.create(shop=shop, file=ContentFile(b"x", name="a.csv"), original_name="secret name.csv", **values)
    Upload.objects.filter(pk=made.pk).update(created_at=timezone.now() - timedelta(minutes=minutes_ago))
    return made


def test_nothing_wrong(well):
    assert health.problems() == {}
    call_command("watch_service", once=True)
    assert mail.outbox == []


def test_a_stopped_worker(well, make_shop):
    did("worker", 10 * 60)
    assert list(health.problems()) == ["worker"]
    running = upload(make_shop()[0], status="running", started_at=timezone.now())
    assert health.problems() == {}  # silent because it is busy
    Upload.objects.filter(pk=running.pk).update(started_at=timezone.now() - timedelta(hours=1))
    assert list(health.problems()) == ["worker"]


def test_a_stuck_queue_and_our_failures(well, make_shop):
    shop, _ = make_shop()
    upload(shop, minutes_ago=5)
    upload(shop, status="failed", reason="columns", finished_at=timezone.now())  # the shop's file: not our alarm
    assert health.problems() == {}
    upload(shop, minutes_ago=40)
    upload(shop, status="failed", reason=reasons.OURS, finished_at=timezone.now())
    assert set(health.problems()) == {"queue", "imports"}


def test_backups(well):
    did("backup", 25 * HOUR)
    assert health.problems() == {}
    did("backup", 30 * HOUR)
    assert "30 hours" in health.problems()["backup"]
    health.status_file("backup").unlink()
    assert "no backup yet" in health.problems()["backup"]
    User.objects.update(date_joined=timezone.now())  # a new server: the first backup is still to come
    assert health.problems() == {}


def test_disk_and_database(well, monkeypatch):
    monkeypatch.setattr(shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(100, 90, 10))
    assert list(health.problems()) == ["disk"]

    def broken():
        raise DatabaseError
    monkeypatch.setattr(health, "import_problems", broken)
    assert set(health.problems()) == {"database", "disk"}


def test_one_email_per_problem_and_one_when_it_is_over(well, make_shop):
    shop, _ = make_shop(name="Private Shop")
    upload(shop, minutes_ago=40)
    for _ in range(3):
        call_command("watch_service", once=True)
    assert [m.subject for m in mail.outbox] == ["[Dukaan] Problem: queue"]
    assert mail.outbox[0].to == ["keeper@example.com"]
    did("backup", 30 * HOUR)
    call_command("watch_service", once=True)
    assert mail.outbox[1].subject == "[Dukaan] Problem: queue, backup"
    Upload.objects.all().delete()
    call_command("watch_service", once=True)
    assert mail.outbox[2].subject == "[Dukaan] Solved: queue" and "Still wrong" in mail.outbox[2].body
    did("backup")
    for _ in range(2):
        call_command("watch_service", once=True)
    assert len(mail.outbox) == 4 and "All is well again" in mail.outbox[3].body
    assert not any(word in m.body + m.subject for m in mail.outbox for word in ("Private Shop", "secret name", "owner@"))


def test_a_lasting_problem_is_repeated_daily(well):
    health.status_file("backup").unlink()
    call_command("watch_service", once=True)
    watch_service.save_known({"backup": time.time() - 25 * HOUR})
    call_command("watch_service", once=True)
    assert len(mail.outbox) == 2


def test_an_alert_that_could_not_be_sent_is_tried_again(well, monkeypatch):
    health.status_file("backup").unlink()
    with monkeypatch.context() as broken:
        broken.setattr(watch_service, "send_mail", lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError()))
        with pytest.raises(ConnectionRefusedError):
            call_command("watch_service", once=True)
    call_command("watch_service", once=True)
    assert len(mail.outbox) == 1


def test_the_outside_heartbeat_stops_when_something_is_wrong(well, settings, monkeypatch):
    settings.HEARTBEAT_URL, calls = "https://heartbeat.example/x", []

    def refuse(url, timeout):
        calls.append(url)
        raise OSError
    monkeypatch.setattr(watch_service.urllib.request, "urlopen", refuse)
    call_command("watch_service", once=True)  # its failure is not ours
    assert calls == [settings.HEARTBEAT_URL]
    health.status_file("backup").unlink()
    call_command("watch_service", once=True)
    assert len(calls) == 1


def test_it_needs_an_address(well, settings):
    call_command("watch_service", test=True)
    assert "test" in mail.outbox[0].body
    settings.ALERT_EMAIL = ""
    with pytest.raises(CommandError):
        call_command("watch_service", once=True)


def test_the_worker_says_it_is_alive(db):
    assert health.age("worker") is None
    call_command("run_imports", once=True)
    assert health.age("worker") < timedelta(seconds=30)


def test_health_page(client, db, settings):
    settings.SECURE_SSL_REDIRECT = True
    assert client.get("/healthz/").content == b"ok"
    assert client.get("/").status_code == 301


@pytest.mark.parametrize("sent, seen", [("203.0.113.7", "203.0.113.7"), ("2001:db8::1", "2001:db8::1"),
                                        ("nonsense", "10.0.0.2"), (None, "10.0.0.2")])
def test_visitor_address(rf, sent, seen):
    request = rf.get("/", REMOTE_ADDR="10.0.0.2", **({"HTTP_X_REAL_IP": sent} if sent else {}))
    visitor_address(lambda r: HttpResponse())(request)
    assert request.META["REMOTE_ADDR"] == seen


def test_the_address_header_is_ignored_by_default(settings):
    assert "core.middleware.visitor_address" not in settings.MIDDLEWARE
