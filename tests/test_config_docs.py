"""The configuration the README documents has to reach the container (issue #304).

The Compose stack has no `env_file:`, only an explicit `environment:` list, so a variable that the README
table documents and `.env.example` invites you to set does nothing in the container unless that list carries
it. `CHRONICLE_MAX_BODY_BYTES` and `CHRONICLE_SYNC_MAX_GIT_MB` were documented but never forwarded, which
silently kept the defaults for exactly the two hardening knobs.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
# Set by the Compose command line (`--data /data`), not by the environment of the container.
PASSED_AS_ARGUMENT = {"CHRONICLE_DATA"}


def _read_app_environment_names() -> set[str]:
    """Every CHRONICLE_* name that chronicle/ actually reads from the environment."""
    pattern = re.compile(
        r'os\.environ(?:\.get\(|\[)"(CHRONICLE_[A-Z0-9_]+)"'
        r'|_env_(?:flag|float|int)\("(CHRONICLE_[A-Z0-9_]+)"'
    )
    names: set[str] = set()
    for path in (ROOT / "chronicle").rglob("*.py"):
        for match in pattern.finditer(path.read_text(encoding="utf-8")):
            names.add(match.group(1) or match.group(2))
    return names


def _compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def _example_names() -> set[str]:
    names = set()
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^(CHRONICLE_[A-Z0-9_]+)=", line.strip())
        if match:
            names.add(match.group(1))
    return names


def test_every_variable_the_app_reads_reaches_the_container():
    forwarded = set(_compose()["services"]["api"]["environment"])
    app_names = _read_app_environment_names()

    assert app_names, "no CHRONICLE_* variable found in chronicle/ — the extraction broke"
    missing = sorted(app_names - forwarded - PASSED_AS_ARGUMENT)
    assert not missing, (
        "the api service does not forward these variables, so a value in .env is ignored: "
        + ", ".join(missing)
    )


def test_every_compose_template_variable_is_documented_in_the_example():
    """.env.example is what an operator copies, so every ${CHRONICLE_*} in Compose belongs in it."""
    compose_text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    templated = set(re.findall(r"\$\{(CHRONICLE_[A-Z0-9_]+)", compose_text))

    assert templated, "no ${CHRONICLE_*} placeholder found in docker-compose.yml"
    missing = sorted(templated - _example_names())
    assert not missing, ".env.example does not document: " + ", ".join(missing)


def test_the_documented_limits_are_the_defaults_of_the_code():
    """A value in .env.example that already differs from the default hides a behaviour change."""
    from chronicle import body_limit, sync

    names = _example_names()
    values = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^(CHRONICLE_[A-Z0-9_]+)=(.*)$", line.strip())
        if match:
            values[match.group(1)] = match.group(2)

    if "CHRONICLE_MAX_BODY_BYTES" in names:
        assert int(values["CHRONICLE_MAX_BODY_BYTES"]) == body_limit.DEFAULT_MAX_BODY_BYTES
    if "CHRONICLE_SYNC_MAX_GIT_MB" in names:
        assert int(values["CHRONICLE_SYNC_MAX_GIT_MB"]) == sync.DEFAULT_MAX_GIT_MB
