import os
from io import StringIO
from unittest import mock

import pytest
from django.core.management import CommandError, call_command
from django.db import IntegrityError

from ..models import Group, User


def test_createsuperuser_command(db):
    # given

    # when
    call_command("createsuperuser", email="testAdmin@example.com", interactive=False)

    # then
    assert User.objects.count() == 1
    assert User.objects.get(
        email="testAdmin@example.com", is_staff=True, is_superuser=True
    )
    assert Group.objects.count() == 1
    assert Group.objects.get(name="Full Access")


def test_createsuperuser_command_dont_override_group(db):
    # given
    group = Group.objects.create(name="Full Access")

    # when
    call_command("createsuperuser", email="testAdmin@example.com", interactive=False)

    # then
    assert User.objects.count() == 1
    assert User.objects.get(
        email="testAdmin@example.com", is_staff=True, is_superuser=True
    )
    group.refresh_from_db()
    assert not group.permissions.all()


@mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_EMAIL": "adminTest@example.com"})
def test_createsuperuser_command_email_from_settings(db):
    # given

    # when
    call_command("createsuperuser", interactive=False)

    # then
    assert User.objects.count() == 1
    assert User.objects.get(
        email="adminTest@example.com", is_staff=True, is_superuser=True
    )
    assert Group.objects.count() == 1
    assert Group.objects.get(name="Full Access")


# B-2662: `--skip-if-exists` es lo que usa `scripts/railway-entrypoint.sh` en cada arranque.
SUPERUSER_ENV = {
    "DJANGO_SUPERUSER_EMAIL": "boot@example.com",
    "DJANGO_SUPERUSER_PASSWORD": "fake'\"`echo x`; password",
}
COMMAND_PATH = "saleor.account.management.commands.createsuperuser"


def _bootstrap_superuser():
    out, err = StringIO(), StringIO()
    call_command(
        "createsuperuser",
        interactive=False,
        skip_if_exists=True,
        stdout=out,
        stderr=err,
    )
    return out.getvalue() + err.getvalue()


@mock.patch.dict(os.environ, SUPERUSER_ENV)
def test_createsuperuser_skip_if_exists_creates_user_from_env(db):
    # when
    output = _bootstrap_superuser()

    # then
    user = User.objects.get(email="boot@example.com", is_superuser=True)
    assert user.check_password(SUPERUSER_ENV["DJANGO_SUPERUSER_PASSWORD"])
    assert user.groups.get().name == "Full Access"
    assert SUPERUSER_ENV["DJANGO_SUPERUSER_PASSWORD"] not in output
    assert SUPERUSER_ENV["DJANGO_SUPERUSER_EMAIL"] not in output


@pytest.mark.parametrize(
    "email", ["boot@example.com", "boot@EXAMPLE.com", "Boot@example.com"]
)
def test_createsuperuser_skip_if_exists_does_not_touch_existing_user(db, email):
    # given
    user = User.objects.create(email="boot@example.com")
    user.set_password("original-password")
    user.save()

    # when
    with mock.patch.dict(
        os.environ, {**SUPERUSER_ENV, "DJANGO_SUPERUSER_EMAIL": email}
    ):
        output = _bootstrap_superuser()

    # then
    user.refresh_from_db()
    assert User.objects.count() == 1
    assert user.check_password("original-password")
    assert not user.is_staff
    assert not user.is_superuser
    assert not user.groups.exists()
    assert "already exists" in output
    assert email not in output


def test_createsuperuser_skip_if_exists_existing_user_without_password_env(db):
    # given
    User.objects.create(email="boot@example.com")

    # when
    with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_EMAIL": "boot@example.com"}):
        os.environ.pop("DJANGO_SUPERUSER_PASSWORD", None)
        output = _bootstrap_superuser()

    # then
    assert "already exists" in output


@pytest.mark.parametrize(
    ("env", "missing"),
    [
        ({"DJANGO_SUPERUSER_PASSWORD": "fake-password"}, "email"),
        (
            {
                "DJANGO_SUPERUSER_EMAIL": "",
                "DJANGO_SUPERUSER_PASSWORD": "fake-password",
            },
            "Email",
        ),
        ({"DJANGO_SUPERUSER_EMAIL": "boot@example.com"}, "PASSWORD"),
        (
            {
                "DJANGO_SUPERUSER_EMAIL": "boot@example.com",
                "DJANGO_SUPERUSER_PASSWORD": "",
            },
            "PASSWORD",
        ),
    ],
)
def test_createsuperuser_skip_if_exists_missing_variables(db, env, missing):
    # given
    with mock.patch.dict(os.environ, env):
        for name in SUPERUSER_ENV.keys() - env.keys():
            os.environ.pop(name, None)

        # when / then
        with pytest.raises(CommandError, match=missing):
            _bootstrap_superuser()

    assert not User.objects.exists()


def _create_twice(**user_data):
    User.objects.create(email=user_data["email"])
    User.objects.create(email=user_data["email"])


@pytest.mark.parametrize(
    "target",
    [
        # the other service committed before the username validation
        "Command._validate_username",
        # ... or between the lookup and the insert (IntegrityError)
        "dangerously_get_or_create_superuser",
    ],
)
@mock.patch.dict(os.environ, SUPERUSER_ENV)
def test_createsuperuser_skip_if_exists_survives_concurrent_creation(db, target):
    # given: another service creates the user after the first existence check
    side_effect = {
        "Command._validate_username": lambda *args: "Error: That email is taken.",
        "dangerously_get_or_create_superuser": _create_twice,
    }[target]

    with (
        mock.patch(f"{COMMAND_PATH}.{target}", side_effect=side_effect),
        mock.patch(f"{COMMAND_PATH}.Command._user_exists", side_effect=[False, True]),
    ):
        # when
        output = _bootstrap_superuser()

    # then: no error and the connection is still usable
    assert "already exists" in output
    assert not User.objects.exists()


@mock.patch.dict(os.environ, SUPERUSER_ENV)
def test_createsuperuser_skip_if_exists_reraises_unrelated_errors(db):
    with mock.patch(
        f"{COMMAND_PATH}.dangerously_get_or_create_superuser",
        side_effect=IntegrityError("unrelated"),
    ):
        with pytest.raises(IntegrityError, match="unrelated"):
            _bootstrap_superuser()
