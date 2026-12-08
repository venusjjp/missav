"""持续存在的 Playwright 浏览器会话，供“打开网页”和“解析”分步使用。"""

import queue
import threading
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


PAGE_CONTENT_RETRY_SECONDS = 10


class BrowserError(RuntimeError):
    """浏览器操作失败。"""


class _Command:
    def __init__(self, action, payload=None):
        self.action = action
        self.payload = payload
        self.result = queue.Queue()


class BrowserSession:
    """在独立线程中持有 Playwright，所有浏览器操作都串行执行。"""

    def __init__(self, log=print):
        self._log = log
        self._commands = queue.Queue()
        self._fatal_error = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def open(self, url, timeout=90):
        return self._call("open", url, timeout)

    def read_html(self, timeout=30):
        return self._call("read_html", None, timeout)

    def close(self, timeout=15):
        return self._call("close", None, timeout)

    def shutdown(self):
        self._commands.put(_Command("shutdown"))
        self._thread.join(timeout=3)

    def _call(self, action, payload, timeout):
        if self._fatal_error:
            raise BrowserError(self._fatal_error)

        command = _Command(action, payload)
        self._commands.put(command)
        try:
            status, value = command.result.get(timeout=timeout)
        except queue.Empty as exc:
            raise BrowserError("浏览器响应超时，请重试。") from exc
        if status == "error":
            raise BrowserError(value)
        return value

    def _run(self):
        try:
            with sync_playwright() as playwright:
                self._playwright = playwright
                self._browser = None
                self._context = None
                while True:
                    command = self._commands.get()
                    if command.action == "shutdown":
                        self._close_browser()
                        command.result.put(("ok", None))
                        return

                    try:
                        if command.action == "open":
                            value = self._open(command.payload)
                        elif command.action == "read_html":
                            value = self._read_html()
                        elif command.action == "close":
                            self._close_browser()
                            value = None
                        else:
                            raise BrowserError(f"未知浏览器操作：{command.action}")
                    except Exception as exc:
                        command.result.put(("error", str(exc)))
                    else:
                        command.result.put(("ok", value))
        except Exception as exc:
            self._fatal_error = f"浏览器初始化失败：{exc}"
            self._log(self._fatal_error)
            self._fail_pending(self._fatal_error)

    def _fail_pending(self, message):
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return
            if command.action == "shutdown":
                return
            command.result.put(("error", message))

    def _ensure_browser(self):
        if self._browser is not None and self._browser.is_connected():
            return self._browser

        self._close_browser()
        self._log("正在启动 Chromium（有头模式）...")
        self._browser = self._playwright.chromium.launch(headless=False)
        self._context = self._browser.new_context()
        return self._browser

    def _active_page(self):
        if self._context is None:
            return None

        pages = [page for page in self._context.pages if not page.is_closed()]
        for page in reversed(pages):
            try:
                if page.evaluate("document.visibilityState") == "visible":
                    return page
            except PlaywrightError:
                continue
        return pages[-1] if pages else None

    def _ensure_page(self):
        self._ensure_browser()
        page = self._active_page()
        if page is None:
            page = self._context.new_page()
        return page

    def _open(self, url):
        page = self._ensure_page()
        self._log(f"正在打开网页：{url}")
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        except PlaywrightTimeoutError:
            self._log("页面加载超时，但浏览器已打开；可稍后点击“解析”。")
        except PlaywrightError as exc:
            message = str(exc)
            if "invalid url" in message.lower():
                raise BrowserError(f"网址无效：{url}") from exc
            self._log(f"页面跳转未正常结束，继续使用当前页面：{message}")

        if not self._browser.is_connected():
            raise BrowserError("浏览器已关闭，请重新点击“打开网页”。")
        if page.is_closed():
            raise BrowserError("网页已关闭，请重新点击“打开网页”。")
        return page.url

    def _read_html(self):
        page = self._active_page()
        if page is None:
            raise BrowserError("请先点击“打开网页”，并在浏览器中进入正式视频页面。")

        deadline = time.time() + PAGE_CONTENT_RETRY_SECONDS
        last_error = None
        while time.time() < deadline:
            if self._browser is None or not self._browser.is_connected():
                raise BrowserError("浏览器已关闭，请重新点击“打开网页”。")
            if page.is_closed():
                raise BrowserError("网页已关闭，请重新点击“打开网页”。")

            try:
                return page.content(), page.url
            except PlaywrightError as exc:
                last_error = str(exc)
                try:
                    page.wait_for_timeout(300)
                except PlaywrightError as wait_exc:
                    raise BrowserError("网页已关闭，请重新点击“打开网页”。") from wait_exc
                page = self._active_page() or page

        raise BrowserError(f"读取当前页面失败：{last_error or '页面持续跳转'}")

    def _close_browser(self):
        if self._browser is not None:
            try:
                self._browser.close()
            except PlaywrightError:
                pass
        self._browser = None
        self._context = None
