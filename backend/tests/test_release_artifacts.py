"""Distribution boundaries: bundle identity, pull/source isolation, promotion gates."""

import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

import release_artifacts as release
from app.config import Settings
from app.main import _setup_url
from deployment_gate import Host
from promote_release import eligible

ROOT = Path(__file__).resolve().parents[2]
REVISION = "a" * 40
VERSION = (
    "v"
    + tomllib.loads((ROOT / "backend/pyproject.toml").read_text())["project"]["version"]
    + "-alpha"
)
IMAGES = {
    "api": release.IMAGE_PREFIX + "api@sha256:" + "1" * 64,
    "web": release.IMAGE_PREFIX + "web@sha256:" + "2" * 64,
    "db": "postgres@sha256:" + "3" * 64,
}


@pytest.fixture
def packaged(tmp_path):
    out = tmp_path / "bundle"
    release.bundle(out, VERSION, REVISION, IMAGES)
    return out


def test_bundle_is_reproducible(packaged, tmp_path):
    other = tmp_path / "second"
    release.bundle(other, VERSION, REVISION, IMAGES)
    for file in packaged.iterdir():
        assert file.read_bytes() == (other / file.name).read_bytes()
    assert release.verify(packaged)["images"] == IMAGES


def test_every_release_file_keeps_its_name_as_a_github_asset(packaged):
    # GitHub renames an uploaded asset whose name starts or ends with a period or
    # holds other characters: the source project's v0.5.1-alpha's ".env.example" reached its draft
    # as
    # "default.env.example", and SHA256SUMS named a file the download lacked.
    # The rule is GitHub's, stated here — not read back from release_artifacts.
    kept = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*[A-Za-z0-9]")
    names = sorted(file.name for file in packaged.iterdir())
    assert names == [
        "SHA256SUMS",
        "docker-compose.yml",
        "env.example",
        "release.json",
    ]
    assert [name for name in names if not kept.fullmatch(name)] == []
    assert (packaged / "env.example").read_bytes() == (ROOT / "release.env.example").read_bytes()


@pytest.mark.parametrize(
    "name",
    ["docker-compose.yml", "env.example", "release.json", "SHA256SUMS"],
)
def test_changed_asset_is_refused(packaged, name):
    with (packaged / name).open("ab") as file:
        file.write(b" ")
    with pytest.raises(ValueError, match="checksum mismatch|SHA256SUMS mismatch"):
        release.verify(packaged)


@pytest.mark.parametrize(
    "services",
    [("api",), ("migrate",), ("web",), ("db",), ("api", "migrate")],
)
@pytest.mark.parametrize("interpolated", [False, True])
def test_compose_images_must_match_manifest_even_with_valid_checksums(
    packaged, monkeypatch, services, interpolated
):
    monkeypatch.setenv("POSTGRES_PASSWORD", "test-only")
    compose = (packaged / "docker-compose.yml").read_text()
    for service in services:
        expected = IMAGES["api" if service == "migrate" else service]
        replacement = (
            "${REVIEW_IMAGE}" if interpolated else expected.split("@")[0] + "@sha256:" + "9" * 64
        )
        if interpolated:
            # Even an environment that resolves to the right digest must not
            # turn a supposedly literal release pin into an operator override.
            monkeypatch.setenv("REVIEW_IMAGE", expected)
        anchor = f"  {service}:\n    image: {expected}"
        assert compose.count(anchor) == 1
        compose = compose.replace(anchor, f"  {service}:\n    image: {replacement}")
    (packaged / "docker-compose.yml").write_text(compose)
    manifest = json.loads((packaged / "release.json").read_text())
    manifest["assets"]["docker-compose.yml"] = release.checksum(packaged / "docker-compose.yml")
    (packaged / "release.json").write_text(json.dumps(manifest) + "\n")
    (packaged / "SHA256SUMS").write_text(
        "".join(
            f"{release.checksum(packaged / name)}  {name}\n"
            for name in sorted(release.PAYLOADS | {"release.json"})
        )
    )
    with pytest.raises(ValueError, match="Compose image does not match manifest"):
        release.verify(packaged)


def test_bundle_image_verification_ignores_callers_compose_environment(
    packaged, monkeypatch, tmp_path
):
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    (unrelated / "compose.yml").write_text("services: {}\n")
    monkeypatch.chdir(unrelated)
    monkeypatch.setenv("COMPOSE_FILE", str(unrelated / "compose.yml"))
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "unrelated-project")
    monkeypatch.setenv("DOCKER_HOST", "tcp://127.0.0.1:1")
    monkeypatch.setenv("SERIALBOX_API_IMAGE", "wrong:latest")
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    assert not (packaged / ".env").exists()
    assert release.verify(packaged)["images"] == IMAGES


@pytest.mark.parametrize("bad", ["latest", "v0.0.0-alpha", "v1.2.3;echo bad", "v1.2.3-beta"])
def test_invalid_or_mismatched_version_is_refused(bad):
    with pytest.raises(ValueError):
        release.validate_version(bad, REVISION)


@pytest.mark.parametrize(
    "bad",
    [
        "ghcr.io/deusmaximus/serialbox-api:latest",
        "sha256:" + "1" * 64,
        "ghcr.io/other/api@sha256:" + "1" * 64,
    ],
)
def test_only_digest_in_correct_repository_is_accepted(bad):
    with pytest.raises(ValueError, match="must name"):
        release.image_ref("api", bad)


def test_existing_bundle_is_never_replaced(packaged):
    with pytest.raises(ValueError, match="must be empty"):
        release.bundle(packaged, VERSION, REVISION, IMAGES)


def compose_config(directory, *files, env=None):
    command = ["docker", "compose", "--project-directory", str(directory)]
    for file in files:
        command += ["-f", str(file)]
    return json.loads(
        subprocess.check_output(
            [*command, "config", "--format", "json"],
            cwd=directory,
            env={**os.environ, "POSTGRES_PASSWORD": "test-only", **(env or {})},
            text=True,
        )
    )


def test_downloaded_compose_needs_no_checkout_and_cannot_float(packaged):
    (packaged / ".env").write_text("POSTGRES_PASSWORD=temporary\n")
    services = compose_config(
        packaged,
        packaged / "docker-compose.yml",
        env={
            "SERIALBOX_API_IMAGE": "wrong:latest",
            "SERIALBOX_WEB_IMAGE": "wrong:latest",
            "SERIALBOX_DB_IMAGE": "wrong:latest",
        },
    )["services"]
    assert all("build" not in value for value in services.values())
    for component in ("api", "web", "db"):
        assert services[component]["image"] == IMAGES[component]
    assert services["migrate"]["image"] == IMAGES["api"]
    assert not services["api"].get("ports") and not services["db"].get("ports")
    assert services["web"]["ports"][0]["host_ip"] == "127.0.0.1"


def test_source_override_ignores_published_images(tmp_path):
    for name in ("docker-compose.yml", "docker-compose.build.yml"):
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    (tmp_path / ".env").write_text("POSTGRES_PASSWORD=temporary\n")
    services = compose_config(
        tmp_path,
        tmp_path / "docker-compose.yml",
        tmp_path / "docker-compose.build.yml",
        env={
            "SERIALBOX_API_IMAGE": IMAGES["api"],
            "SERIALBOX_WEB_IMAGE": IMAGES["web"],
            "SERIALBOX_SOURCE_TAG": "review",
            "SERIALBOX_SOURCE_REVISION": REVISION,
        },
    )["services"]
    for service, component in (("api", "api"), ("migrate", "api"), ("web", "web")):
        assert services[service]["image"] == f"serialbox-{component}:review"
        assert services[service]["pull_policy"] == "build"
        assert services[service]["build"]["args"]["SOURCE_REVISION"] == REVISION


# --- The release template beside the source template (#19) ----------------------------
# An operator of a downloaded bundle has only `env.example` (`release.env.example`). A
# setting it leaves out takes its default without anyone choosing it, and for one that
# revision 001 reads once, the default becomes the installation's fact (rule 6).

SOURCE_TEMPLATE = ROOT / ".env.example"
RELEASE_TEMPLATE = ROOT / "release.env.example"
#: A setting line, set or commented out: `NAME=` or `# NAME=`. Prose never starts so.
SETTING_LINE = re.compile(r"#?\s*([A-Z][A-Z0-9_]*)=")

#: Every setting `.env.example` documents and the release template leaves out, and why.
#: Literal, so that a new setting in `.env.example` fails here until someone decides
#: whether a bundle's operator needs it. In: what that operator must decide before the
#: first start, or cannot change afterwards. Out: what only a source checkout reads, and
#: what is optional and can be set at any time with nothing lost, which the template's
#: last line leaves to the docs site's configuration reference.
LEFT_OUT_OF_THE_RELEASE_TEMPLATE = {
    "COMPOSE_PATH_SEPARATOR": "a source checkout's; goes with COMPOSE_FILE",
    "COMPOSE_FILE": "a source checkout's; names docker-compose.build.yml, which no bundle has",
    "POSTGRES_HOST": "a source-run API's; the bundle's containers are pinned to db:5432",
    "POSTGRES_PORT": "a source-run API's; the bundle publishes no database port",
    "DATABASE_URL": "points away from the db service the bundle starts; never a bundle's",
    "ALLOWED_ORIGINS": "optional, rarely needed, can be set at any time",
    "MCP_OAUTH_ALLOWED_REDIRECT_URIS": "optional narrowing, can be set at any time",
    "AUDIT_RETENTION_DAYS": "optional; unset keeps every row, can be set at any time",
}


def template_settings(path: Path) -> list[str]:
    return [m[1] for line in path.read_text().splitlines() if (m := SETTING_LINE.match(line))]


def explanation_of(path: Path, name: str) -> list[str]:
    """The comment lines directly above the setting's one line, top to bottom."""
    lines = path.read_text().splitlines()
    at = [i for i, line in enumerate(lines) if (m := SETTING_LINE.match(line)) and m[1] == name]
    assert len(at) == 1, f"{path.name} names {name} on {len(at)} lines"
    above = []
    for line in reversed(lines[: at[0]]):
        if not line.startswith("#"):
            break
        above.insert(0, line)
    return above + [lines[at[0]]]


@pytest.mark.parametrize("template", [SOURCE_TEMPLATE, RELEASE_TEMPLATE], ids=["source", "bundle"])
def test_no_template_names_a_currency_or_a_setting_for_one(template):
    """#58: an installation's reference currency is one somebody chose, at the first
    claim. Neither template carries a setting for it, a default for it, or a line about
    it, so no operator reads past a currency and gets it. Until #58 both carried
    `# REFERENCE_CURRENCY=AUD` and its read-once warning (#19)."""
    # Guards against a parse that saw nothing: the template is the one with settings.
    assert "POSTGRES_PASSWORD" in template_settings(template)
    assert [name for name in template_settings(template) if "CURRENCY" in name.upper()] == []
    assert [line for line in template.read_text().splitlines() if "currency" in line.lower()] == []


def test_every_setting_the_source_template_documents_is_released_or_left_out_for_a_reason():
    # Compared with a literal that is not empty, so a parse that saw nothing cannot pass.
    source, release = template_settings(SOURCE_TEMPLATE), template_settings(RELEASE_TEMPLATE)
    assert sorted(set(source) - set(release)) == sorted(LEFT_OUT_OF_THE_RELEASE_TEMPLATE)
    assert sorted(set(release) - set(source)) == []


# --- What each template says a setting costs (#57) --------------------------------------
# A setting both templates carry is explained the same way in both where it has a cost an
# operator must know before choosing: read once, a lockout, an installation identity, a
# port the host firewall does not cover, a sign-in the change refuses (#60). Phrases, not
# whole blocks: the release template stays short, so it may say less than `.env.example`,
# but never leaves a consequence out.

#: The postgres image reads these only when it initialises an empty data directory: the
#: image's documentation says so ("will only have an effect if you start the container
#: with a data directory that is empty"), and #57 measured it against `postgres:16`.
READ_ONCE_BY_THE_DB_IMAGE = (
    "Read once, when the db service first initialises its empty volume",
    "Changing one here afterwards does not change the database",
    "the migrate service and the API connect with the new value and are refused",
)
RE_AUTHORISES = "every linked MCP client re-authorises"

#: Every setting both templates carry, and what each must say in both, in the comment
#: directly above it. Literal, so that a setting new to both fails the sweep below until
#: someone decides whether it has a consequence to state.
WARNED_IN_BOTH_TEMPLATES = {
    "POSTGRES_USER": READ_ONCE_BY_THE_DB_IMAGE,
    "POSTGRES_PASSWORD": READ_ONCE_BY_THE_DB_IMAGE,
    "POSTGRES_DB": READ_ONCE_BY_THE_DB_IMAGE,
    "WEB_BIND": (
        "opens the login to that network over plain HTTP",
        "On Linux, a host firewall does NOT block a published Docker port",
    ),
    "ALLOWED_HOSTS": (
        "421 Misdirected Request",
        "lock you out of your own install",
        "Nothing is written or lost while it is wrong: fix the line, then `docker compose up -d`",
    ),
    "PUBLIC_BASE_URL": (
        "a save from the browser is 403",
        "the identity MCP clients are bound to",
        RE_AUTHORISES,
    ),
    "MCP_OAUTH_SIGNING_KEY": ("Installation identity like PUBLIC_BASE_URL", RE_AUTHORISES),
    # #60, and what a change ends since #101; each phrase measured by
    # tests/test_sign_in_changes.py.
    "AUTH_MODE": (
        "docker compose exec api python -m app.auth.recovery",
        "signs out every browser session the other mode opened",
        "personal access tokens keep working",
        "with the setup token the API prints",
        "the administrator has no password",
        "reset-password --principal <id> --login-name <name>",
        "`list-principals`",
        "A start in local mode unlinks every MCP client",
        "not revoked at the provider",
    ),
    "OIDC_ISSUER": (
        "exactly as the provider's discovery document spells it",
        # #128: what an issuer an earlier version accepted and this one refuses needs.
        "A value an earlier version accepted and this one refuses",
        "cannot be kept: written as the provider spells it, a changed text is a new issuer",
        "next sign-in is refused",
        "signs out every browser session and unlinks every MCP client the old issuer opened",
        "not revoked at the old provider",
        "`rebind-oidc` first",
        "sign in at the new provider with the setup token the API prints",
    ),
}
#: The rest of the settings both carry, and why the release template owes nothing more.
NOT_WARNED_IN_BOTH_TEMPLATES = {
    "WEB_PORT": "only where the stack answers; changed at any time, nothing lost",
    "TRUSTED_PROXIES": "left wrong, every visitor counts as the proxy: a degradation, mended "
    "at any time",
    "OIDC_CLIENT_ID": "a wrong value fails the next sign-in; nothing is stored",
    "OIDC_CLIENT_SECRET": "a wrong value fails the next sign-in; nothing is stored",
}


def comment_above(path: Path, name: str) -> str:
    """The comment directly above the run of setting lines that names `name`, as one line
    of prose. A run, because one comment explains settings written together (the three
    POSTGRES_* lines), and a setting may be written twice as two examples."""
    lines = path.read_text().splitlines()
    named = [i for i, line in enumerate(lines) if (m := SETTING_LINE.match(line)) and m[1] == name]
    assert named, f"{path.name} does not name {name}"
    start = named[0]
    while start > 0 and SETTING_LINE.match(lines[start - 1]):
        start -= 1
    end = named[0]
    while end + 1 < len(lines) and SETTING_LINE.match(lines[end + 1]):
        end += 1
    assert named[-1] <= end, f"{path.name} names {name} in two places"
    above = []
    for line in reversed(lines[:start]):
        if not line.startswith("#") or SETTING_LINE.match(line):
            break
        above.insert(0, line.removeprefix("#").strip())
    return " ".join(" ".join(above).split())


def test_every_setting_both_templates_carry_is_warned_in_both_or_exempt_for_a_reason():
    # Compared with literals that are not empty, so a parse that saw nothing cannot pass.
    both = set(template_settings(SOURCE_TEMPLATE)) & set(template_settings(RELEASE_TEMPLATE))
    assert sorted(both) == sorted([*WARNED_IN_BOTH_TEMPLATES, *NOT_WARNED_IN_BOTH_TEMPLATES])
    assert set(WARNED_IN_BOTH_TEMPLATES).isdisjoint(NOT_WARNED_IN_BOTH_TEMPLATES)


@pytest.mark.parametrize("template", [SOURCE_TEMPLATE, RELEASE_TEMPLATE], ids=["source", "bundle"])
@pytest.mark.parametrize(
    ("name", "warning"),
    sorted(WARNED_IN_BOTH_TEMPLATES.items()),
    ids=sorted(WARNED_IN_BOTH_TEMPLATES),
)
def test_each_template_gives_the_settings_warning_directly_above_it(name, warning, template):
    said = comment_above(template, name)
    assert [phrase for phrase in warning if phrase not in said] == []


def test_a_bundles_env_file_reaches_the_first_migration(packaged):
    """What the operator writes in `.env` is only a choice if it reaches `migrate`, the
    service that runs the revisions, as well as the api: the database password is the
    one both need. (#19 held this through the reference currency's setting, which #58
    removed.)"""
    env = (packaged / "env.example").read_text()
    assert env.count("POSTGRES_PASSWORD=change-me\n") == 1
    env = env.replace("POSTGRES_PASSWORD=change-me\n", "POSTGRES_PASSWORD=a-bundle-password\n")
    (packaged / ".env").write_text(env)
    services = compose_config(packaged, packaged / "docker-compose.yml")["services"]
    for service in ("migrate", "api"):
        environment = services[service].get("environment", {})
        assert environment.get("POSTGRES_PASSWORD") == "a-bundle-password"
        assert [name for name in environment if "CURRENCY" in name] == []


#: (what `.env` says, what the shell says, the address `web` publishes on). Each row's
#: values differ from the defaults where they can, so a row that falls back is seen.
PUBLISHED_ADDRESSES = [
    ({}, {}, ("127.0.0.1", "8080")),
    ({"WEB_PORT": "8081"}, {}, ("127.0.0.1", "8081")),
    ({"WEB_PORT": ""}, {}, ("127.0.0.1", "8080")),
    ({"WEB_PORT": None}, {"WEB_PORT": "8082"}, ("127.0.0.1", "8082")),
    ({"WEB_PORT": "8081"}, {"WEB_PORT": "8082"}, ("127.0.0.1", "8082")),
    ({"WEB_BIND": "192.0.2.10", "WEB_PORT": "8081"}, {}, ("192.0.2.10", "8081")),
    ({"WEB_BIND": None}, {"WEB_BIND": "192.0.2.10"}, ("192.0.2.10", "8080")),
]


@pytest.mark.parametrize(
    ("dotenv", "shell", "published"),
    PUBLISHED_ADDRESSES,
    ids=[
        "defaults",
        "dotenv-port",
        "blank-port",
        "shell-port",
        "shell-beats-dotenv",
        "dotenv-bind",
        "shell-bind",
    ],
)
def test_the_api_sees_the_address_web_publishes(packaged, monkeypatch, dotenv, shell, published):
    """#75: the api names the published address in the setup token's log line and admits
    WEB_BIND's in its Host allowlist, so it must read the WEB_BIND and WEB_PORT Compose
    published with, wherever the operator set them. `env_file` alone hands the api only
    `.env`'s, and Compose's own default when `.env` says nothing never reaches it."""
    for key in ("WEB_BIND", "WEB_PORT", "PUBLIC_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    lines = (packaged / "env.example").read_text().splitlines()
    for key, value in dotenv.items():
        [at] = [i for i, line in enumerate(lines) if line.startswith(f"{key}=")]
        if value is None:
            del lines[at]
        else:
            lines[at] = f"{key}={value}"
    (packaged / ".env").write_text("\n".join(lines) + "\n")
    services = compose_config(packaged, packaged / "docker-compose.yml", env=shell)["services"]

    [port] = services["web"]["ports"]
    assert (port["host_ip"], port["published"]) == published
    api = services["api"]["environment"]
    assert (api["WEB_BIND"], api["WEB_PORT"]) == published
    config = Settings(_env_file=None, web_bind=api["WEB_BIND"], web_port=api["WEB_PORT"])
    host = "localhost" if published[0] == "127.0.0.1" else published[0]
    assert _setup_url(config) == f"http://{host}:{published[1]}/setup"


def candidate():
    return {
        "path": ".github/workflows/release-candidate.yml",
        "event": "workflow_dispatch",
        "status": "completed",
        "run_attempt": 1,
        "conclusion": "success",
        "head_sha": REVISION,
        "repository": {"full_name": "DeusMaximus/serialbox"},
    }


def test_successful_candidate_at_exact_revision_can_be_promoted(packaged):
    eligible(candidate(), release.verify(packaged))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("path", ".github/workflows/ci.yml"),
        ("event", "pull_request"),
        ("status", "in_progress"),
        ("run_attempt", 2),
        ("conclusion", "failure"),
        ("conclusion", "cancelled"),
        ("head_sha", "b" * 40),
        ("repository", {"full_name": "other/serialbox"}),
    ],
)
def test_ungated_or_different_candidate_is_refused(packaged, key, value):
    record = candidate()
    record[key] = value
    with pytest.raises(ValueError, match="successful release-candidate"):
        eligible(record, release.verify(packaged))


@pytest.mark.parametrize("source", [False, True])
def test_deployment_gate_selects_source_explicitly(monkeypatch, source):
    commands = []
    monkeypatch.setattr(Host, "run", lambda self, command, **kwargs: commands.append(command))
    Host("unused", "/unused", source_build=source).up()
    assert len(commands) == 1
    assert ("-f docker-compose.build.yml" in commands[0]) is source
    assert ("--build" in commands[0]) is source
    assert ("--no-build" in commands[0]) is not source


@pytest.mark.parametrize(
    "block",
    [
        None,
        "tag",
        "head",
        "existing-release",
        "web-conflict",
        "registry-error",
        "candidate-drift-api",
        "candidate-drift-web",
        "copy-drift-api",
        "copy-drift-web",
        "retry-api",
        "retry-web",
        "retry-both",
        "download-renamed",
        "download-missing",
        "download-altered",
        "download-other",
    ],
)
def test_promotion_preflights_every_image_before_copying(monkeypatch, packaged, tmp_path, block):
    import sys
    from types import SimpleNamespace

    import promote_release as promote

    writes = []
    downloads = []
    monkeypatch.setattr(sys, "argv", ["promote_release.py", "123", str(packaged)])
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setattr(promote, "api", lambda path: candidate())

    def read(*args):
        if args == ("git", "rev-parse", "FETCH_HEAD^{commit}"):
            return "b" * 40 if block == "tag" else REVISION
        if args == ("git", "rev-parse", "HEAD"):
            return "b" * 40 if block == "head" else REVISION
        assert args[:2] == ("gh", "api")
        return json.dumps([[{"tag_name": VERSION}]] if block == "existing-release" else [[]])

    def invoke(args, **kwargs):
        if args[:3] == ["git", "fetch", "origin"]:
            return SimpleNamespace(returncode=0)
        if args[:3] == ["gh", "release", "download"]:
            # What GitHub serves back for the draft: the uploads, as renamed,
            # dropped or altered by the upload in the failure cases.
            assert args[3] == VERSION and "--dir" in args
            target = Path(args[args.index("--dir") + 1])
            target.mkdir(parents=True)
            if block == "download-other":
                # A complete, self-consistent bundle — just not the gated one.
                release.bundle(
                    target, VERSION, REVISION, {**IMAGES, "web": IMAGES["web"][:-64] + "8" * 64}
                )
                downloads.append(target)
                return SimpleNamespace(returncode=0)
            for file in packaged.iterdir():
                name = file.name
                if block == "download-renamed" and name == "env.example":
                    name = "default.env.example"
                if block == "download-missing" and name == "env.example":
                    continue
                shutil.copyfile(file, target / name)
            if block == "download-altered":
                with (target / "docker-compose.yml").open("ab") as file:
                    file.write(b" ")
            downloads.append(target)
            return SimpleNamespace(returncode=0)
        if args[:4] == ["docker", "buildx", "imagetools", "inspect"]:
            component = "web" if "serialbox-web:" in args[4] else "api"
            if block in (f"retry-{component}", "retry-both"):
                return SimpleNamespace(
                    returncode=0, stdout=json.dumps(IMAGES[component].split("@")[1])
                )
            if block == "web-conflict" and "serialbox-web:" in args[4]:
                return SimpleNamespace(returncode=0, stdout=json.dumps("sha256:" + "9" * 64))
            if block == "registry-error":
                return SimpleNamespace(returncode=1, stderr="connection refused")
            return SimpleNamespace(returncode=1, stderr="manifest unknown")
        writes.append(args)
        return SimpleNamespace(returncode=0)

    def inspect(reference):
        component = "web" if "serialbox-web" in reference else "api"
        if block == f"candidate-drift-{component}" and "@" in reference:
            return "sha256:" + "9" * 64
        if block == f"copy-drift-{component}" and "@" not in reference:
            return "sha256:" + "9" * 64
        return IMAGES[component].split("@")[1]

    monkeypatch.setattr(promote, "run", read)
    monkeypatch.setattr(promote, "subprocess", SimpleNamespace(run=invoke))
    monkeypatch.setattr(promote, "digest", inspect)
    copies = [
        [
            "docker",
            "buildx",
            "imagetools",
            "create",
            "--prefer-index=false",
            "--tag",
            release.IMAGE_PREFIX + component + ":" + VERSION,
            IMAGES[component],
        ]
        for component in ("api", "web")
    ]
    if block and block.startswith("copy-drift-"):
        with pytest.raises(ValueError, match="promotion changed the tested image index"):
            promote.main()
        count = 1 if block.endswith("api") else 2
        assert writes == copies[:count], "digest drift must stop copying and release creation"
    elif block and block.startswith("download-"):
        expected = "differs from the gated" if block == "download-other" else "do not verify"
        with pytest.raises(ValueError, match=expected):
            promote.main()
        assert len(writes) == 3 and writes[2][:3] == ["gh", "release", "create"]
        assert len(downloads) == 1, "the draft must be read back after it is created"
    elif block and not block.startswith("retry-"):
        with pytest.raises(ValueError):
            promote.main()
        assert writes == [], "a failed preflight must not copy even the first image"
        assert downloads == []
    else:
        promote.main()
        assert len(writes) == 3
        assert writes[:2] == copies
        assert writes[2][:4] == ["gh", "release", "create", VERSION]
        assert "--draft" in writes[2] and "--prerelease" in writes[2]
        assert "--verify-tag" in writes[2]
        for name in release.PAYLOADS | {"release.json", "SHA256SUMS"}:
            assert str(packaged / name) in writes[2]
        assert len(downloads) == 1, "the draft must be read back and verified"


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (None, None),
        ("image-api", "api is not running the configured image"),
        ("image-migrate", "migrate is not running the configured image"),
        ("image-web", "web is not running the configured image"),
        ("revision", "api did not come from the reviewed source revision"),
        ("version", "api version label mismatch"),
        ("migrate-running", "migrations did not complete successfully"),
        ("migrate-failed", "migrations did not complete successfully"),
        ("different-migrate", "API and migrations ran different images"),
    ],
)
def test_running_identity_explains_resolved_compose_context(monkeypatch, capsys, failure, message):
    refs = {
        "api": "serialbox-api:custom",
        "migrate": "serialbox-api:custom",
        "web": "serialbox-web:custom",
    }
    if failure == "different-migrate":
        refs["migrate"] = "serialbox-api:other"

    def read(*args):
        if args == ("docker", "compose", "config", "--format", "json"):
            return json.dumps(
                {
                    "name": "review-project",
                    "services": {
                        service: {"image": ref, "environment": {"SECRET": "never-print-this"}}
                        for service, ref in refs.items()
                    },
                }
            )
        if args[:4] == ("docker", "compose", "ps", "-aq"):
            return "container-" + args[4]
        if args[:3] == ("docker", "image", "inspect"):
            return json.dumps([{"Id": "id-" + args[3]}])
        assert args[:2] == ("docker", "inspect")
        service = args[2].removeprefix("container-")
        return json.dumps(
            [
                {
                    "Image": "stale" if failure == f"image-{service}" else "id-" + refs[service],
                    "Config": {
                        "Labels": {
                            "org.opencontainers.image.revision": (
                                "wrong" if failure == "revision" else REVISION
                            ),
                            "org.opencontainers.image.version": (
                                "wrong" if failure == "version" else VERSION
                            ),
                        },
                    },
                    "State": {
                        "Status": "running" if failure == "migrate-running" else "exited",
                        "ExitCode": 1 if failure == "migrate-failed" else 0,
                    },
                }
            ]
        )

    monkeypatch.setattr(release, "run", read)
    if failure:
        with pytest.raises(ValueError, match=message) as error:
            release.verify_running(REVISION, VERSION)
        diagnostic = str(error.value)
        assert "review-project" in diagnostic
        for service, ref in refs.items():
            assert f"{service}={ref}" in diagnostic
        for setting in ("COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "SERIALBOX_SOURCE_TAG"):
            assert setting in diagnostic
        assert "never-print-this" not in diagnostic + capsys.readouterr().out
    else:
        release.verify_running(REVISION, VERSION)
        assert "match the configured artifacts and source" in capsys.readouterr().out
