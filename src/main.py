import sys
import threading
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import webview
from src.api_bridge import ApiBridge
from src.config import get_resource_path, load_config
from src.utils.asset_server import AssetServer


def main() -> None:
    cfg = load_config()
    asset_server = AssetServer(cfg["notes_dir"])
    asset_server.start()

    bridge = ApiBridge(asset_server)
    index_html = get_resource_path("web/index.html")

    window = webview.create_window(
        title="StudyRagNote",
        url=str(index_html),
        js_api=bridge,
        width=1280,
        height=820,
        min_size=(900, 600),
    )
    if window is None:
        asset_server.stop()
        return

    bridge.attach_window(window)

    def _on_closing() -> bool:
        if bridge.should_allow_close():
            return True
        threading.Timer(0.01, bridge.request_close_confirm).start()
        return False

    window.events.closing += _on_closing
    try:
        webview.start(http_server=True)
    finally:
        asset_server.stop()

    def should_allow_close(self) -> bool:
        return self._allow_close

    def request_close_confirm(self) -> None:
        self._push_js("__openCloseConfirmModal", {})

    def _destroy_window(self) -> None:
        if self._window is not None:
            self._window.destroy()

    def confirm_exit(self) -> bool:
        self._allow_close = True
        threading.Timer(0.05, self._destroy_window).start()
        return True


if __name__ == "__main__":
    main()