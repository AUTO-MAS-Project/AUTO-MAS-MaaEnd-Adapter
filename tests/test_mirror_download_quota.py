"""The actual MaaEnd program-update and prefetch entry points do not pre-sign links."""

import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from packaging.version import Version

from auto_mas_maaend_adapter.expander import MaaEndExpander
from auto_mas_maaend_adapter.tools import script_update
from auto_mas_maaend_adapter.tools.script_update import request_release

MIRROR = "https://mirror.example/maaend.zip"
PACKAGE = b"mock official MaaEnd archive"
DIGEST = hashlib.sha256(PACKAGE).hexdigest()


def release(tag):
    return {
        "tag_name": tag,
        "assets": [
            {
                "name": f"MaaEnd-win-x86_64-{tag}.zip",
                "size": len(PACKAGE),
                "digest": f"sha256:{DIGEST}",
            }
        ],
    }


@pytest.fixture
def providers(monkeypatch, tmp_path):
    root = tmp_path / "maaend"
    root.mkdir()
    (root / "interface.json").write_text('{"version": "v3.2.0"}', encoding="utf-8")
    update = SimpleNamespace(
        TakeoverEnabled=True,
        Channel="stable",
        PackageMode="full",
        MirrorChyanCDK=" fake-script ",
    )
    settings = SimpleNamespace(
        Update=SimpleNamespace(MirrorChyanCDK=" fake-global ", FluxdownTakeoverAll=True)
    )
    config = SimpleNamespace(Info=SimpleNamespace(Path=root), Update=update)
    monkeypatch.setattr(
        script_update, "Config", SimpleNamespace(setting=settings, proxy=None)
    )
    monkeypatch.setattr(
        script_update, "read_install", lambda _: (Version("3.1.0"), "x86_64")
    )
    monkeypatch.setattr(
        script_update, "request_release", AsyncMock(return_value=release("v3.2.0"))
    )
    monkeypatch.setattr(
        script_update.script_install, "verify_installed_files", lambda *_: False
    )

    async def mirror(*args, **kwargs):
        return {
            "data": {"version_name": "v3.2.0", "update_type": "full", "url": MIRROR}
        }

    auth = AsyncMock(side_effect=mirror)
    monkeypatch.setattr(script_update, "request_mirror_resource", auth)

    async def download(url, destination, **kwargs):
        destination.write_bytes(PACKAGE)

    transfer = AsyncMock(side_effect=download)
    incremental = AsyncMock(return_value=False)
    monkeypatch.setattr(script_update, "download_file", transfer)
    monkeypatch.setattr(script_update, "download_incremental", incremental)
    return SimpleNamespace(
        root=root,
        config=config,
        settings=settings,
        auth=auth,
        transfer=transfer,
        incremental=incremental,
    )


@pytest.mark.parametrize("script_key", [" fake-script ", " "])
async def test_generic_rechecks_leave_cdk_authorization_to_specialist(
    providers, script_key
):
    p = providers
    p.config.Update.MirrorChyanCDK = script_key
    for _ in range(2):
        candidate = await script_update.check_update(p.root, p.config)
        assert candidate.source == "GitHub" and candidate.digest == DIGEST
        assert await MaaEndExpander.check_prefetch(p.config) == []
    p.auth.assert_not_awaited()
    p.transfer.assert_not_awaited()
    assert not (p.root.parent / "data" / "maaend_update").exists()

    # Use the specialist prefetch entry point, not just its download helper.
    expander = SimpleNamespace(script_config=p.config)
    await MaaEndExpander.prefetch_script_update(expander)
    candidate = expander._update_candidate
    assert candidate.destination.read_bytes() == PACKAGE
    key = script_key.strip() or p.settings.Update.MirrorChyanCDK.strip()
    p.auth.assert_awaited_once_with(
        "MaaEnd",
        params={"cdk": key, "os": "win", "arch": "x64", "channel": "stable"},
        proxy=None,
    )
    assert p.transfer.await_args.args[0] == MIRROR
    assert p.transfer.await_args.kwargs["source"] == "MirrorChyan"


@pytest.mark.parametrize("rebuilt", [True, False])
async def test_incremental_signs_only_for_full_fallback(providers, rebuilt):
    p = providers
    p.config.Update.PackageMode = "incremental"
    assert await MaaEndExpander.check_prefetch(p.config) == []

    async def rebuild(_, destination, *args, **kwargs):
        p.auth.assert_not_awaited()
        assert kwargs["official_url"].startswith("https://github.com/MaaEnd/MaaEnd/")
        assert kwargs["guard_speed"]
        if rebuilt:
            destination.write_bytes(PACKAGE)
        return rebuilt

    p.incremental.side_effect = rebuild
    expander = SimpleNamespace(script_config=p.config)
    await MaaEndExpander.prefetch_script_update(expander)
    assert expander._update_candidate.destination.read_bytes() == PACKAGE
    p.incremental.assert_awaited_once()
    if rebuilt:
        p.auth.assert_not_awaited()
        p.transfer.assert_not_awaited()
    else:
        p.auth.assert_awaited_once()
        p.transfer.assert_awaited_once()
        assert p.transfer.await_args.args[0] == MIRROR


@pytest.mark.parametrize("recover_native", [True, False])
async def test_github_prefetch_remains_for_no_cdk_and_exact_native_recovery(
    providers, monkeypatch, recover_native
):
    p = providers
    if recover_native:
        monkeypatch.setattr(
            script_update, "read_install", lambda _: (Version("3.3.0"), "x86_64")
        )
        (p.root / "interface.json").write_text(
            '{"version": "v3.3.0"}', encoding="utf-8"
        )
        exact = AsyncMock(return_value=release("v3.3.0"))
        monkeypatch.setattr(script_update, "request_release_for_version", exact)
        expected_tag = "v3.3.0"
    else:
        p.config.Update.MirrorChyanCDK = ""
        p.settings.Update.MirrorChyanCDK = ""
        expected_tag = "v3.2.0"

    [request] = await MaaEndExpander.check_prefetch(p.config)
    expected_url = (
        f"https://github.com/MaaEnd/MaaEnd/releases/download/{expected_tag}/"
        f"MaaEnd-win-x86_64-{expected_tag}.zip"
    )
    assert request.url == expected_url and request.content_hash == DIGEST
    prepared = await script_update.prepare_update(p.root, p.config)
    assert prepared.target == Version(expected_tag)
    assert p.transfer.await_args.args[0] == expected_url
    assert p.transfer.await_args.kwargs["source"] == "GitHub"
    assert p.transfer.await_args.kwargs["downloader"] == "fluxdown"
    p.auth.assert_not_awaited()
    if recover_native:
        assert exact.await_count == 2
        exact.assert_awaited_with(Version("3.3.0"), "v3.3.0")


@pytest.mark.parametrize(
    ("beta_published", "expected_tag"),
    [
        ("2026-11-26T14:37:11Z", "v3.3.0"),
        ("2026-11-28T14:37:11Z", "v3.3.0-rc.1"),
    ],
)
async def test_beta_channel_recovers_after_same_version_promotion(
    providers, monkeypatch, beta_published, expected_tag
):
    p = providers
    p.config.Update.Channel = "beta"
    monkeypatch.setattr(
        script_update, "read_install", lambda _: (Version("3.3.0"), "x86_64")
    )
    receipt = script_update.script_install.record_path(p.root, "installed.json")
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text('{"version":"3.3.0rc1"}', encoding="utf-8")
    payload = [
        {**release("v3.3.0-rc.1"), "prerelease": True, "published_at": beta_published},
        {**release("v3.3.0"), "published_at": "2026-11-27T12:29:53Z"},
    ]
    client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    monkeypatch.setattr(
        script_update.httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=transport, **kwargs),
    )
    monkeypatch.setattr(script_update, "request_release", request_release)
    p.auth.side_effect = None
    p.auth.return_value = {
        "data": {"version_name": expected_tag, "update_type": "full", "url": MIRROR}
    }

    prepared = await script_update.prepare_update(p.root, p.config)

    assert prepared.target == Version(expected_tag)
    assert prepared.destination.read_bytes() == PACKAGE


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"update_type": "incremental"}, "完整包版本"),
        ({"version_name": "v3.2.1"}, "完整包版本"),
        ({"url": "http://mirror.example/maaend.zip"}, "下载地址无效"),
        ({"url": "https://user:pass@mirror.example/maaend.zip"}, "下载地址无效"),
    ],
)
async def test_invalid_authorization_never_downloads(providers, changes, message):
    p = providers
    p.auth.side_effect = None
    p.auth.return_value = {
        "data": {
            "version_name": "v3.2.0",
            "update_type": "full",
            "url": MIRROR,
            **changes,
        }
    }
    assert await MaaEndExpander.check_prefetch(p.config) == []
    p.auth.assert_not_awaited()
    with pytest.raises(ValueError, match=message):
        await script_update.prepare_update(p.root, p.config)
    p.auth.assert_awaited_once()
    p.transfer.assert_not_awaited()
    assert not list((p.root.parent / "data" / "maaend_update").iterdir())


async def test_mirror_bytes_still_need_official_digest(providers):
    p = providers

    async def wrong_bytes(_, destination, **kwargs):
        destination.write_bytes(b"x" * len(PACKAGE))

    p.transfer.side_effect = wrong_bytes
    with pytest.raises(ValueError, match="SHA256"):
        await script_update.prepare_update(p.root, p.config)
    p.auth.assert_awaited_once()
    p.transfer.assert_awaited_once()
    assert not list((p.root.parent / "data" / "maaend_update").iterdir())
