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
SKIPPED_EXISTING = "Superuser creation skipped: the user already exists."
SKIPPED_NOT_SUPERUSER = (
    "Superuser creation skipped: a user with that email exists but is not a "
    "superuser; not modified."
)


def _run_bootstrap_superuser():
    out, err = StringIO(), StringIO()
    call_command(
        "createsuperuser",
        interactive=False,
        skip_if_exists=True,
        stdout=out,
        stderr=err,
    )
    return out.getvalue(), err.getvalue()


def _bootstrap_superuser():
    return "".join(_run_bootstrap_superuser())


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
    assert SKIPPED_NOT_SUPERUSER in output
    assert email not in output


def test_createsuperuser_skip_if_exists_existing_user_without_password_env(db):
    # given
    User.objects.create(email="boot@example.com")

    # when
    with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_EMAIL": "boot@example.com"}):
        os.environ.pop("DJANGO_SUPERUSER_PASSWORD", None)
        output = _bootstrap_superuser()

    # then
    assert SKIPPED_NOT_SUPERUSER in output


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


@pytest.mark.parametrize(
    ("is_superuser", "expected_out", "expected_err"),
    [
        (True, SKIPPED_EXISTING, ""),
        (False, "", SKIPPED_NOT_SUPERUSER),
    ],
)
def test_createsuperuser_skip_if_exists_reports_existing_user(
    db, is_superuser, expected_out, expected_err
):
    # given
    User.objects.create(email="boot@example.com", is_superuser=is_superuser)

    # when
    with mock.patch.dict(os.environ, SUPERUSER_ENV):
        out, err = _run_bootstrap_superuser()

    # then
    assert out.strip() == expected_out
    assert err.strip() == expected_err
    assert User.objects.get().is_superuser is is_superuser


def _insert_duplicate(**user_data):
    User.objects.create(email=user_data["email"])


@pytest.mark.parametrize(
    ("is_superuser", "expected_out", "expected_err"),
    [
        (True, SKIPPED_EXISTING, ""),
        (False, "", SKIPPED_NOT_SUPERUSER),
    ],
)
@pytest.mark.parametrize(
    "mocks",
    [
        # the other service committed before the username validation
        {},
        # ... between the validation and the lookup that precedes the insert
        {"Command._validate_username": {"return_value": None}},
        # ... between that lookup and the insert (IntegrityError)
        {
            "Command._validate_username": {"return_value": None},
            "dangerously_get_or_create_superuser": {"side_effect": _insert_duplicate},
        },
    ],
    ids=["validation", "lookup", "insert"],
)
@mock.patch.dict(os.environ, SUPERUSER_ENV)
def test_createsuperuser_skip_if_exists_survives_concurrent_creation(
    db, mocks, is_superuser, expected_out, expected_err
):
    # given: another service created the user after the first existence check
    User.objects.create(email="boot@example.com", is_superuser=is_superuser)
    patches = [
        mock.patch(f"{COMMAND_PATH}.{target}", **kwargs)
        for target, kwargs in mocks.items()
    ]
    first_check_misses = mock.patch(
        f"{COMMAND_PATH}.Command._user_exists", side_effect=[False, True]
    )

    # when
    for patch in [*patches, first_check_misses]:
        patch.start()
    try:
        out, err = _run_bootstrap_superuser()
    finally:
        mock.patch.stopall()

    # then: no error, the right report and the connection is still usable
    assert out.strip() == expected_out
    assert err.strip().endswith(expected_err)
    assert ("not a superuser" in err) is not is_superuser
    assert User.objects.get().is_superuser is is_superuser


def test_createsuperuser_skip_if_exists_requires_noinput(db):
    with pytest.raises(CommandError, match="--skip-if-exists requires --noinput"):
        call_command("createsuperuser", skip_if_exists=True, interactive=True)

    assert not User.objects.exists()


@mock.patch.dict(os.environ, SUPERUSER_ENV)
def test_createsuperuser_skip_if_exists_reraises_unrelated_errors(db):
    with mock.patch(
        f"{COMMAND_PATH}.dangerously_get_or_create_superuser",
        side_effect=IntegrityError("unrelated"),
    ):
        with pytest.raises(IntegrityError, match="unrelated"):
            _bootstrap_superuser()
