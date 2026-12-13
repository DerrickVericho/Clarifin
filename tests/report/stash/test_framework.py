from pathlib import Path

import pytest

from report.stash.errors import FrameworkException
from report.stash.framework import load_framework, load_inputs

ENTRY_POINTS = "12345678"


def write(folder: Path, name: str, text: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.toml").write_text(text, encoding="utf-8")


def test_entry_point_mapping_adds_to_common() -> None:
    general = load_inputs("1")
    bank = load_inputs("4")

    assert "loans" not in general
    assert bank["loans"] == ("LoansThirdParties", "LoansRelatedParties?")
    assert bank["total_assets"] == general["total_assets"] == ("Assets",)


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
def test_common_framework_uses_only_names_every_mapping_provides(
    entry_point: str,
) -> None:
    framework = load_framework("common")
    provided = set(load_inputs(entry_point)) | set(framework.derived)

    used = {term for terms in framework.derived.values() for term in terms}
    for metric in framework.metrics.values():
        used |= {metric.num, metric.den}
    for check in framework.checks.values():
        used |= {*check.left, *check.right}

    assert {term.lstrip("-") for term in used} <= provided


def test_misspelt_key_is_rejected(tmp_path: Path) -> None:
    write(
        tmp_path,
        "common",
        '[framework]\nname = "common"\n\n[metrics]\n'
        'roe = { label = "ROE", num = "a", den = "b", anualize = true }\n',
    )

    with pytest.raises(FrameworkException, match="anualize"):
        load_framework("common", tmp_path)


def test_malformed_concept_is_rejected(tmp_path: Path) -> None:
    write(
        tmp_path,
        "common",
        '[mapping]\nname = "common"\n\n[inputs]\nassets = ["idx-cor:Assets"]\n',
    )

    with pytest.raises(FrameworkException, match="not a concept"):
        load_inputs("1", tmp_path)


def test_entry_point_claimed_twice_is_rejected(tmp_path: Path) -> None:
    write(tmp_path, "common", '[mapping]\nname = "common"\n\n[inputs]\n')
    for name in ("first", "second"):
        write(
            tmp_path,
            name,
            f'[mapping]\nname = "{name}"\nentry_point = "4"\n\n[inputs]\n',
        )

    with pytest.raises(FrameworkException, match="first, second"):
        load_inputs("4", tmp_path)


def test_sector_framework_replaces_keys_of_the_one_it_extends(tmp_path: Path) -> None:
    write(
        tmp_path,
        "common",
        '[framework]\nname = "common"\n\n[checks]\n'
        'balance = { left = ["a"], right = ["b"] }\n'
        'cash = { left = ["c"], right = ["d"] }\n',
    )
    write(
        tmp_path,
        "bank",
        '[framework]\nname = "bank"\nextends = "common"\n\n[checks]\n'
        'balance = { left = ["a"], right = ["b", "e"] }\n',
    )

    framework = load_framework("bank", tmp_path)

    assert framework.checks["balance"].right == ("b", "e")
    assert framework.checks["cash"].right == ("d",)


def test_extending_a_framework_that_extends_is_rejected(tmp_path: Path) -> None:
    write(tmp_path, "common", '[framework]\nname = "common"\n')
    write(tmp_path, "mid", '[framework]\nname = "mid"\nextends = "common"\n')
    write(tmp_path, "leaf", '[framework]\nname = "leaf"\nextends = "mid"\n')

    with pytest.raises(FrameworkException, match="extends another"):
        load_framework("leaf", tmp_path)


def test_derived_value_built_from_itself_is_rejected(tmp_path: Path) -> None:
    write(
        tmp_path,
        "common",
        '[framework]\nname = "common"\n\n[derived]\na = ["b"]\nb = ["-a"]\n',
    )

    with pytest.raises(FrameworkException, match="built from itself"):
        load_framework("common", tmp_path)
