"""推送报错截图时跳过物品识别诊断图。"""

import os
from pathlib import Path

import pytest

from auto_mas_maaend_adapter.notifications import collect_recent_error_images

_PNG_HEADER = b"\x89PNG\r\n\x1a\n"
_FAR_PAST = 0
_FAR_FUTURE = 2**63 - 1


def _write_png(directory: Path, name: str, mark: bytes, *, age_seconds: int) -> Path:
    """写一张内容可辨认的 PNG 替身，并把修改时间设成 age_seconds 秒前。"""

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(_PNG_HEADER + mark)
    base_ns = 2_000_000_000 * 10**9
    stamp_ns = base_ns - age_seconds * 10**9
    os.utime(path, ns=(stamp_ns, stamp_ns))
    return path


def _marks(images) -> list[bytes]:
    return [image.data[len(_PNG_HEADER) :] for image in images]


@pytest.fixture
def on_error_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "debug" / "on_error"
    directory.mkdir(parents=True)
    return directory


def test_icon_recognition_diagnostics_are_skipped(tmp_path: Path, on_error_dir: Path):
    """物品识别诊断图不推送，正常报错截图照旧附带。"""

    _write_png(
        on_error_dir,
        "2026.12.01-14.38.39.712_IconRecognitionDiagnosticScreencap.png",
        b"diagnostic",
        age_seconds=60,
    )
    _write_png(
        on_error_dir,
        "2026.12.01-14.37.02.262_TrialOfSwordmancyFight.png",
        b"fight",
        age_seconds=300,
    )

    images = collect_recent_error_images(
        tmp_path, started_at_ns=_FAR_PAST, ended_at_ns=_FAR_FUTURE
    )

    assert _marks(images) == [b"fight"]
    assert [image.id for image in images] == ["maaend-error-1"]


def test_diagnostics_do_not_take_the_three_image_limit(
    tmp_path: Path, on_error_dir: Path
):
    """诊断图比真实报错截图新时，也不能占掉三张上限。"""

    for index in range(3):
        _write_png(
            on_error_dir,
            f"2026.12.01-14.4{index}.00.000_IconRecognitionDiagnosticScreencap.png",
            f"diagnostic-{index}".encode(),
            age_seconds=10 + index,
        )
    for index in range(3):
        _write_png(
            on_error_dir,
            f"2026.12.01-14.3{index}.00.000_AutoStockpileRelayNodeDecision.png",
            f"error-{index}".encode(),
            age_seconds=100 + index,
        )

    images = collect_recent_error_images(
        tmp_path, started_at_ns=_FAR_PAST, ended_at_ns=_FAR_FUTURE
    )

    # 三张真实报错截图按修改时间从新到旧：error-0 是 100 秒前，error-2 是 102 秒前
    assert _marks(images) == [b"error-0", b"error-1", b"error-2"]


def test_mas_saved_diagnostic_paths_are_still_attached(tmp_path: Path):
    """MAS 自己保存的失败截图（diagnostic_paths）不受过滤影响。"""

    saved = _write_png(
        tmp_path / "shots", "maaend_failure.png", b"mas-shot", age_seconds=30
    )

    images = collect_recent_error_images(
        tmp_path,
        started_at_ns=_FAR_PAST,
        ended_at_ns=_FAR_FUTURE,
        diagnostic_paths=(saved,),
    )

    assert _marks(images) == [b"mas-shot"]
