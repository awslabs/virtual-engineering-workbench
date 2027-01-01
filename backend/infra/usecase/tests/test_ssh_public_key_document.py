import os
import pathlib
import re
import subprocess

import aws_cdk
import pytest
from aws_cdk.assertions import Template

from infra import config
from infra.usecase import product_publishing_enablement_app_stack as stack_module

ACCOUNT = "111111111111"
REGION = "eu-west-1"
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
SCRIPT = pathlib.Path(stack_module.__file__).parent / "scripts" / "ssh_public_key.sh"


def _document() -> dict:
    app_config = config.AppConfig(
        account=ACCOUNT,
        region=REGION,
        environment="dev",
        web_app_account="222222222222",
        component_name="product-publishing-enablement",
        environment_config=config.env_config["dev"],
        component_specific=config.product_publishing_enablement_app_config["dev"],
    )
    stack = stack_module.ProductPublishingEnablementAppStack(
        aws_cdk.App(),
        "ProductPublishingEnablementTest",
        app_config=app_config,
        image_service_account_id="333333333333",
        catalog_service_account_id="444444444444",
        web_application_account="222222222222",
        env=aws_cdk.Environment(account=ACCOUNT, region=REGION),
    )
    (document,) = Template.from_stack(stack).find_resources("AWS::SSM::Document").values()
    return document["Properties"]


def test_the_stack_creates_the_key_document_the_session_credentials_may_send():
    document = _document()

    assert document["Name"] == "VEW-SshPublicKey"
    assert document["DocumentType"] == "Command"
    run_command = document["Content"]["mainSteps"][0]["inputs"]["runCommand"]
    assert "exec runuser -u ubuntu -- sh -s -- \"$key\" <<'SSH_KEY_PUSH'" in run_command
    assert run_command[-1] == "SSH_KEY_PUSH"


@pytest.mark.parametrize(
    "value",
    [
        KEY,
        "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQ==",
        "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTY=",
    ],
)
def test_the_key_pattern_takes_a_public_key(value):
    assert re.fullmatch(stack_module.SSH_PUBLIC_KEY_PATTERN, value)


@pytest.mark.parametrize(
    "value",
    [
        f"{KEY} me@laptop",
        f"{KEY}'; touch /tmp/x; '",
        f"{KEY}\nssh-ed25519 AAAA",
        "ssh-dss AAAAB3NzaC1kc3MAAACBAP==",
        'command="sh" ssh-ed25519 AAAA',
        "",
    ],
)
def test_the_key_pattern_refuses_anything_else(value):
    assert not re.search(stack_module.SSH_PUBLIC_KEY_PATTERN, value)


def _run_script(home: pathlib.Path, tmp_path: pathlib.Path) -> subprocess.CompletedProcess:
    # The script finds the home directory through getent; a stand-in points it at the test's directory.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    getent = bin_dir / "getent"
    getent.write_text(f'#!/bin/sh\necho "user:x:1000:1000::{home}:/bin/sh"\n')
    getent.chmod(0o755)
    return subprocess.run(
        ["sh", str(SCRIPT), KEY],
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=True,
    )


def test_the_script_adds_the_key_until_its_expiry(tmp_path):
    home = tmp_path / "home"
    home.mkdir()

    _run_script(home, tmp_path)

    (line,) = (home / ".ssh" / "authorized_keys").read_text().splitlines()
    assert re.fullmatch(rf'expiry-time="\d{{14}}Z" {re.escape(KEY)} vew-ssh-key-push', line)
    assert (home / ".ssh").stat().st_mode & 0o777 == 0o700
    assert (home / ".ssh" / "authorized_keys").stat().st_mode & 0o777 == 0o600


def test_the_script_drops_its_expired_keys_and_keeps_every_other_line(tmp_path):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True, mode=0o700)
    authorized_keys = home / ".ssh" / "authorized_keys"
    authorized_keys.write_text(
        "ssh-ed25519 AAAAown me@laptop\n"
        'expiry-time="20000101000000Z" ssh-ed25519 AAAAold vew-ssh-key-push\n'
        'expiry-time="29990101000000Z" ssh-ed25519 AAAAlive vew-ssh-key-push\n'
    )
    authorized_keys.chmod(0o600)

    _run_script(home, tmp_path)

    lines = authorized_keys.read_text().splitlines()
    assert lines[:2] == [
        "ssh-ed25519 AAAAown me@laptop",
        'expiry-time="29990101000000Z" ssh-ed25519 AAAAlive vew-ssh-key-push',
    ]
    assert lines[2].endswith(f"{KEY} vew-ssh-key-push")
    assert len(lines) == 3
