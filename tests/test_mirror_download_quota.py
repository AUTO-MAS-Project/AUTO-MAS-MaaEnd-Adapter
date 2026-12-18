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


def _stub_secret_storage(monkeypatch):
    from importlib import import_module

    # Keep the real encrypted-field metadata; replace unavailable DPAPI only.
    encrypted = import_module("app.config.fields.encrypted")
    monkeypatch.setattr(encrypted, "normalize_stored_secret", lambda value: value)
    monkeypatch.setattr(encrypted, "decrypt_stored_secret", lambda value: value)


async def _real_task(
    p, monkeypatch, script_key, global_key, package_mode, *, selected=True
):
    from app.config import ConfigCollection, config_manager
    from app.models.config import GlobalConfig
    from app.models.config.game import GameEntry
    from app.models.task import TaskItem, TaskMode, TaskScriptItem, TaskUserItem

    from auto_mas_maaend_adapter.config import MaaEndConfig, MaaEndUserConfig

    _stub_secret_storage(monkeypatch)
    games = ConfigCollection.build([GameEntry])
    await games.activate()
    monkeypatch.setitem(config_manager._collections, "games", games)
    entry = MaaEndConfig.build(
        payload={
            "Game": {"ControllerType": "Win32-Front", "LaunchMode": "MAS"},
            "Update": {
                "TakeoverEnabled": True,
                "MirrorChyanCDK": script_key,
                "PackageMode": package_mode,
            },
        }
    )
    settings = GlobalConfig.build(payload={"Update": {"MirrorChyanCDK": global_key}})
    await entry.activate()
    await settings.activate()
    # The sandbox root isn't a valid user-selected installation path. Only the
    # source is simulated here; the installation/access code uses a real folder.
    object.__setattr__(entry.Info, "Path", p.root)
    monkeypatch.setattr(script_update.Config, "setting", settings)

    task = TaskItem(info={"mode": TaskMode.AUTO_PROXY})
    await task.activate()
    script_id = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(entry.uid), "name": "test"}}
    )
    await task.scripts.commit()
    script = task.scripts[script_id]
    # A configured but unselected account must not authorize update preparation.
    entry.users.add(MaaEndUserConfig)
    if selected:
        uid = entry.users.add(
            MaaEndUserConfig, payload={"Info": {"Status": True, "RemainedDay": 1}}
        )
        script.users.add(
            TaskUserItem, payload={"info": {"user_id": str(uid), "name": "selected"}}
        )
    await entry.users.commit()
    await script.users.commit()
    return task, entry, settings, script


async def _worker_inputs(p, entry, settings, script, monkeypatch):
    from app.execution_session import mirror
    from app.execution_session.remote_runner import (
        project_worker_script,
        sanitize_global_setting,
    )
    from app.models.config import GlobalConfig

    from auto_mas_maaend_adapter import expander
    from auto_mas_maaend_adapter.config import MaaEndConfig

    payload = project_worker_script(entry)
    global_payload = sanitize_global_setting(settings)
    assert "MirrorChyanCDK" not in payload["Update"]
    assert "MirrorChyanCDK" not in global_payload["Update"]
    worker_entry = MaaEndConfig.build(payload=payload)
    worker_settings = GlobalConfig.build(payload=global_payload)
    await worker_entry.activate()
    await worker_settings.activate()
    object.__setattr__(worker_entry.Info, "Path", p.root)
    monkeypatch.setattr(script_update.Config, "setting", worker_settings)
    monkeypatch.setattr(expander, "is_worker", lambda: True)
    assert worker_entry.Update.TakeoverEnabled is True
    assert not worker_entry.Update.MirrorChyanCDK.strip()
    assert not worker_settings.Update.MirrorChyanCDK.strip()

    task, worker_script = await mirror.restore(mirror.snapshot(script))
    return task, MaaEndExpander(worker_script, worker_entry)


@pytest.fixture
def host_update(providers, monkeypatch):
    from auto_mas_maaend_adapter import expander

    p = providers
    (p.root / "MaaEnd.exe").write_bytes(b"fake executable")
    (p.root / "config").mkdir()
    (p.root / "config" / "mxu-MaaEnd.json").write_text("{}", encoding="utf-8")

    async def apply(root, candidate):
        assert script_update.script_install.has_installation_access(root)
        assert candidate.destination.read_bytes() == PACKAGE
        assert candidate.digest == DIGEST and candidate.size == len(PACKAGE)
        script_update.discard_update(candidate)
        return "MaaEnd install verified"

    p.apply = AsyncMock(side_effect=apply)
    monkeypatch.setattr(script_update, "apply_update", p.apply)
    monkeypatch.setattr(script_update, "assert_idle", lambda _root: None)
    monkeypatch.setattr(expander, "load_maaend_controller_protocol", lambda *_: "Win32")
    monkeypatch.setattr(MaaEndExpander, "_refresh_after_program_install", AsyncMock())
    monkeypatch.setattr(
        MaaEndExpander, "_maintenance_window", AsyncMock(return_value=None)
    )
    p.notice = AsyncMock()
    monkeypatch.setattr(expander.Publisher, "send", p.notice)
    monkeypatch.setattr(expander, "push_maintenance_notice", AsyncMock())
    return p


@pytest.mark.parametrize(
    ("script_key", "global_key", "mode", "rebuilt", "source"),
    [
        (" fake-script ", " fake-global ", "full", False, "MirrorChyan"),
        (" ", " fake-global ", "full", False, "MirrorChyan"),
        (" ", " ", "full", False, "GitHub"),
        (" fake-script ", " fake-global ", "incremental", True, None),
        (" fake-script ", " fake-global ", "incremental", False, "MirrorChyan"),
    ],
)
async def test_remote_update_keeps_host_source_and_worker_only_verifies(
    host_update, monkeypatch, script_key, global_key, mode, rebuilt, source
):
    from auto_mas_maaend_adapter.plugin import Plugin

    p = host_update
    _host_task, entry, settings, script = await _real_task(
        p, monkeypatch, script_key, global_key, mode
    )

    async def rebuild(_, destination, *args, **kwargs):
        if rebuilt:
            destination.write_bytes(PACKAGE)
        return rebuilt

    p.incremental.side_effect = rebuild

    # The existing primary-session source is our control. The actual plugin
    # declaration must use that same source with the complete host settings.
    candidate = await script_update.prepare_update(p.root, entry)
    script_update.discard_update(candidate)
    if source:
        assert p.transfer.await_args.kwargs["source"] == source
    p.auth.reset_mock()
    p.transfer.reset_mock()
    p.incremental.reset_mock()

    assert Plugin.decl.execution_session_prepare is not None
    await Plugin.decl.execution_session_prepare(script, entry)
    p.apply.assert_awaited_once()
    assert not script_update.script_install.has_installation_access(p.root)
    if source == "MirrorChyan":
        key = script_key.strip() or global_key.strip()
        p.auth.assert_awaited_once_with(
            "MaaEnd",
            params={"cdk": key, "os": "win", "arch": "x64", "channel": "stable"},
            proxy=None,
        )
        assert p.transfer.await_args.args[0] == MIRROR
    else:
        p.auth.assert_not_awaited()
    if source:
        p.transfer.assert_awaited_once()
        assert p.transfer.await_args.kwargs["source"] == source
        assert p.transfer.await_args.kwargs["content_hash"] == (
            DIGEST if source == "GitHub" else None
        )
    else:
        p.transfer.assert_not_awaited()

    calls = (p.auth.await_count, p.transfer.await_count, p.incremental.await_count)
    task, worker = await _worker_inputs(p, entry, settings, script, monkeypatch)
    try:
        assert worker.task_info is task
        assert await worker.check() is None
        assert worker._program_update_prepared
        assert script_update.script_install.has_installation_access(p.root)
    finally:
        worker._install_access.close()
    assert (
        p.auth.await_count,
        p.transfer.await_count,
        p.incremental.await_count,
    ) == calls
    p.apply.assert_awaited_once()


@pytest.mark.parametrize(
    ("maintained", "with_stale_account"), [(False, False), (True, False), (True, True)]
)
async def test_host_records_actual_skip_without_update_and_worker_honors_it(
    host_update, monkeypatch, maintained, with_stale_account
):
    from uuid import uuid4

    from app.execution_session import mirror
    from app.models.task import TaskUserItem

    from auto_mas_maaend_adapter.plugin import Plugin

    p = host_update
    _host_task, entry, settings, script = await _real_task(
        p, monkeypatch, "fake-script", "", "full", selected=maintained
    )
    if maintained:
        monkeypatch.setattr(
            MaaEndExpander,
            "_maintenance_window",
            AsyncMock(return_value=SimpleNamespace(reason="maintenance test")),
        )
    if with_stale_account:
        stale_id = script.users.add(
            TaskUserItem, payload={"info": {"user_id": str(uuid4()), "name": "stale"}}
        )
        await script.users.commit()
    await Plugin.decl.execution_session_prepare(script, entry)
    assert script.info.status == "跳过"
    assert script._plugin_has_admitted_user is False
    assert all(user.info.status == "跳过" for user in script.users.values())
    if with_stale_account:
        assert [
            entry.info.status for entry in script.users[stale_id].logs.values()
        ] == ["用户配置已删除或替换"]
    task, worker = await _worker_inputs(p, entry, settings, script, monkeypatch)
    assert all(user.info.status == "跳过" for user in worker.script_info.users.values())
    updates = []
    observer = mirror.observe(worker.script_info, updates.append)
    check = AsyncMock(
        side_effect=AssertionError("host already settled the actual task")
    )
    monkeypatch.setattr(worker, "check", check)
    await worker.run()
    check.assert_not_awaited()
    assert worker.task_info is task and worker.script_info.info.status == "跳过"
    # The effective result has already been committed by the host. The worker
    # must not reset those statuses or erase the host's records on replay.
    assert observer is not None
    assert not [event for event in updates if event["type"] == "status"]
    await mirror.apply(
        script,
        {
            "type": "account_admission",
            "admitted": worker.script_info._plugin_has_admitted_user,
        },
    )
    assert script.info.status == "跳过" and script._plugin_has_admitted_user is False
    assert all(user.info.status == "跳过" for user in script.users.values())
    if with_stale_account:
        assert [
            entry.info.status for entry in script.users[stale_id].logs.values()
        ] == ["用户配置已删除或替换"]
    p.auth.assert_not_awaited()
    p.transfer.assert_not_awaited()
    p.apply.assert_not_awaited()


async def test_worker_refuses_new_install_journal_without_downloading(
    host_update, monkeypatch
):
    from auto_mas_maaend_adapter.plugin import Plugin

    p = host_update
    _host_task, entry, settings, script = await _real_task(
        p, monkeypatch, "fake-script", "", "full"
    )
    await Plugin.decl.execution_session_prepare(script, entry)
    _, worker = await _worker_inputs(p, entry, settings, script, monkeypatch)
    workspace = script_update.script_install.workspace(p.root)
    workspace.mkdir(exist_ok=True)
    journal = workspace / "transaction.json"
    journal.write_text("{}", encoding="utf-8")
    try:
        with pytest.raises(
            script_update.script_install.InstallUnsafeError, match="安装状态"
        ):
            await worker.check()
    finally:
        worker._install_access.close()
    assert journal.read_text(encoding="utf-8") == "{}"
    p.auth.assert_awaited_once()
    p.transfer.assert_awaited_once()
    p.apply.assert_awaited_once()


async def test_host_source_failure_keeps_verified_install_without_leaking_or_fallback(
    host_update, monkeypatch
):
    from auto_mas_maaend_adapter.plugin import Plugin

    p = host_update
    _host_task, entry, _, script = await _real_task(
        p, monkeypatch, "fake-script", "", "full"
    )
    p.auth.side_effect = OSError(
        "mirror unavailable: https://mirror.example/?cdk=fake-script"
    )
    await Plugin.decl.execution_session_prepare(script, entry)
    p.auth.assert_awaited_once()
    p.transfer.assert_not_awaited()
    p.apply.assert_not_awaited()
    assert "沿用检查通过" in script.current.log
    assert "fake-script" not in script.current.log
    assert all("fake-script" not in str(call) for call in p.notice.await_args_list)


@pytest.fixture
def staged_handoff(tmp_path, monkeypatch):
    """Use a real installation and ZIP, with only release transport/Windows stubbed."""
    import json
    from zipfile import ZipFile

    from auto_mas_maaend_adapter import expander

    installer = script_update.script_install
    root = tmp_path / "maaend"
    for directory in ("agent", "config", "resource"):
        (root / directory).mkdir(parents=True)
    (root / "config" / "mxu-MaaEnd.json").write_text("{}", encoding="utf-8")

    def executable(label):
        header = bytearray(70)
        header[:2] = b"MZ"
        header[60:64] = (64).to_bytes(4, "little")
        header[64:70] = b"PE\0\0" + (0x8664).to_bytes(2, "little")
        return bytes(header) + label

    def interface(version):
        return json.dumps({"name": "MaaEnd", "version": version}).encode()

    old = {
        "MaaEnd.exe": executable(b"old"),
        "interface.json": interface("3.1.0"),
    }
    for name, payload in old.items():
        (root / name).write_bytes(payload)
    installer._write_receipt(
        root,
        {name: hashlib.sha256(payload).hexdigest() for name, payload in old.items()},
    )
    receipt = installer.record_path(root, "installed.json")

    candidate_dir = tmp_path / "candidate"
    candidate_dir.mkdir()
    archive = candidate_dir / "MaaEnd.zip"
    next_exe = executable(b"new")
    with ZipFile(archive, "w") as output:
        output.writestr("MaaEnd.exe", next_exe)
        output.writestr("interface.json", interface("3.2.0"))
        output.writestr("resource/sample.json", "{}")
        output.writestr("agent/sample.json", "{}")
    prepare = AsyncMock(
        return_value=script_update.PreparedUpdate(
            root,
            script_update.read_install(root),
            Version("3.2.0"),
            "x86_64",
            archive,
            archive.stat().st_size,
            hashlib.sha256(archive.read_bytes()).hexdigest(),
            "full",
        )
    )
    monkeypatch.setattr(script_update, "prepare_update", prepare)
    monkeypatch.setattr(script_update, "assert_idle", lambda _: None)
    monkeypatch.setattr(script_update, "refresh_merged_pipelines", lambda *_: None)
    monkeypatch.setattr(
        MaaEndExpander, "_maintenance_window", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(MaaEndExpander, "_refresh_after_program_install", AsyncMock())
    monkeypatch.setattr(expander, "load_maaend_controller_protocol", lambda *_: "Win32")
    monkeypatch.setattr(expander.Publisher, "send", AsyncMock())
    return SimpleNamespace(
        root=root,
        workspace=installer.workspace(root),
        old=old,
        next_exe=next_exe,
        receipt=receipt,
        prepare=prepare,
    )


@pytest.mark.parametrize(
    "fault", ["no-journal", "corrupt-journal", "missing-journal-with-backup", "cancel"]
)
async def test_host_handoff_settles_only_inert_ready_staging(
    staged_handoff, monkeypatch, fault
):
    import asyncio
    import threading

    from app.core import Config

    from auto_mas_maaend_adapter.plugin import Plugin

    p = staged_handoff
    installer = script_update.script_install
    _host_task, entry, settings, script = await _real_task(
        p, monkeypatch, "", "", "full"
    )
    original_receipt = p.receipt.read_bytes()
    ready = p.workspace / "ready"
    journal = p.workspace / "transaction.json"
    previous = p.workspace / "previous"
    writing = asyncio.Event()
    unblocked = threading.Event()
    loop = asyncio.get_running_loop()

    def fail_first_journal(directory, state, filename="transaction.json"):
        assert directory == p.workspace and filename == journal.name
        assert "phase" not in state and installer.has_installation_access(p.root)
        assert (ready / "MaaEnd.exe").read_bytes() == p.next_exe
        assert not journal.exists() and not previous.exists()
        if fault == "corrupt-journal":
            journal.write_text("{", encoding="utf-8")
        if fault == "cancel":
            loop.call_soon_threadsafe(writing.set)
            assert unblocked.wait(timeout=10)
        raise OSError("simulated failure at the first journal write")

    monkeypatch.setattr(installer, "_write_state", fail_first_journal)
    hook = Plugin.decl.execution_session_prepare
    if fault == "cancel":
        run = asyncio.create_task(hook(script, entry))
        try:
            await asyncio.wait_for(writing.wait(), timeout=10)
        finally:
            run.cancel()
            unblocked.set()
            with pytest.raises(asyncio.CancelledError):
                await run
        assert ready.is_dir() and not journal.exists() and not previous.exists()
    elif fault == "missing-journal-with-backup":
        ready.mkdir(parents=True)
        previous.mkdir()
        backup = previous / "backup.txt"
        backup.write_bytes(b"keep this backup")
        with pytest.raises(installer.InstallUnsafeError):
            await hook(script, entry)
        assert ready.is_dir() and not journal.exists()
        assert backup.read_bytes() == b"keep this backup"
        p.prepare.assert_not_awaited()
    elif fault == "corrupt-journal":
        with pytest.raises(installer.InstallUnsafeError):
            await hook(script, entry)
        assert journal.read_text(encoding="utf-8") == "{"
        assert ready.is_dir() and not previous.exists()
    else:
        await hook(script, entry)
        assert "沿用检查通过" in script.current.log
        _worker_task, worker = await _worker_inputs(
            p, entry, settings, script, monkeypatch
        )
        with monkeypatch.context() as worker_config:
            worker_config.setattr(
                Config, "data_path", Config.data_path / str(entry.uid)
            )
            try:
                assert await worker.check() is None
            finally:
                worker._install_access.close()
        assert not ready.exists() and not (p.workspace / "package").exists()
        assert not journal.exists() and not previous.exists()
        p.prepare.assert_awaited_once()

    assert not installer.has_installation_access(p.root)
    assert script_update.read_install(p.root) == (Version("3.1.0"), "x86_64")
    assert all(
        (p.root / name).read_bytes() == payload for name, payload in p.old.items()
    )
    assert p.receipt.read_bytes() == original_receipt
    assert installer.verify_installed_files(p.root, threading.Event())


async def test_cancel_host_update_releases_install_after_stopping_write(
    host_update, monkeypatch
):
    import asyncio

    from auto_mas_maaend_adapter.plugin import Plugin

    p = host_update
    _host_task, entry, _, script = await _real_task(
        p, monkeypatch, "fake-script", "", "full"
    )
    writing = asyncio.Event()
    stopped = asyncio.Event()

    async def download(*args, **kwargs):
        writing.set()
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    p.transfer.side_effect = download
    task = asyncio.create_task(Plugin.decl.execution_session_prepare(script, entry))
    try:
        await asyncio.wait_for(writing.wait(), timeout=5)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert stopped.is_set()
    with script_update.script_install.installation_access(p.root):
        pass
    p.apply.assert_not_awaited()
    assert not list((p.root.parent / "data" / "maaend_update").iterdir())
