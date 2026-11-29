"""读取本轮 MaaFramework 日志中的云网页登录提示。"""

import json
import os
from pathlib import Path

_LOGIN_NODE = "__ScenePrivateCloudWebLoginRequired"
_JSON_DECODER = json.JSONDecoder()


class CloudWebLoginLog:
    """识别器先记录结果，MXU 随后才会被登录确认窗口阻塞。"""

    def __init__(self, debug_dir: Path):
        self._positions: dict[Path, tuple[tuple[int, int] | None, int]] = {}
        for name in ("maafw.log", "maa.log"):
            path = debug_dir / name
            try:
                info = path.stat()
                self._positions[path] = ((info.st_dev, info.st_ino), info.st_size)
            except OSError:
                self._positions[path] = (None, 0)

    def login_required(self) -> bool:
        return any(self._found_login(path) for path in self._positions)

    def _found_login(self, path: Path) -> bool:
        last_identity, offset = self._positions[path]
        try:
            with path.open("rb") as log:
                info = os.fstat(log.fileno())
                identity = (info.st_dev, info.st_ino)
                if identity != last_identity or info.st_size < offset:
                    offset = 0
                log.seek(offset)
                content = log.read()
        except OSError:
            return False
        end = content.rfind(b"\n") + 1
        self._positions[path] = (identity, offset + end)
        for line in content[:end].decode("utf-8", errors="replace").splitlines():
            if _LOGIN_NODE not in line:
                continue
            _, marker, payload = line.partition("reco [result=")
            if not marker:
                continue
            try:
                result, _ = _JSON_DECODER.raw_decode(payload.lstrip())
            except ValueError:
                continue
            if not isinstance(result, dict) or result.get("name") != _LOGIN_NODE:
                continue
            box = result.get("box")
            if isinstance(box, list) and len(box) == 4 and all(box[2:]):
                return True
        return False
