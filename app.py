import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from urllib.parse import urlparse

import requests

if getattr(sys, "frozen", False):
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "0"

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from clash import ensure_overseas_connection, stop_clash
from dl import clear_segments, concat_ts, download_segments, parse_m3u8
from parse import (
    build_headers,
    build_playlist_m3u8_url,
    extract_token_from_html,
    fetch_video_m3u8,
    get_best_stream,
)


if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
SEGMENT_DIR = BASE_DIR / "segments"
TOKEN_WAIT_SECONDS = 60


class MissAvApp:
    def __init__(self, root):
        self.root = root
        self.root.title("MissAV 视频下载器")
        self.root.geometry("900x600")
        self.root.minsize(760, 480)

        self.events = queue.Queue()
        self.busy = False
        self.main_url = None
        self.video_url = None
        self.session = None
        self.auto_output = ""

        self.url_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.status_var = tk.StringVar(value="等待解析")

        self._build_ui()
        self.root.after(100, self._poll_events)

    def _build_ui(self):
        frame = ttk.Frame(self.root, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(4, weight=1)

        ttk.Label(frame, text="页面网址：").grid(row=0, column=0, sticky="w")
        self.url_entry = ttk.Entry(frame, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=(6, 6))
        self.url_entry.bind("<Return>", lambda _event: self.start_parse())
        self.parse_btn = ttk.Button(frame, text="解析", command=self.start_parse)
        self.parse_btn.grid(row=0, column=2, sticky="ew")

        ttk.Label(frame, text="保存文件：").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(frame, textvariable=self.output_var).grid(
            row=1, column=1, sticky="ew", padx=(6, 6), pady=(8, 0)
        )
        ttk.Button(frame, text="浏览...", command=self.choose_output).grid(
            row=1, column=2, sticky="ew", pady=(8, 0)
        )

        bar = ttk.Frame(frame)
        bar.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 8))
        self.download_btn = ttk.Button(
            bar, text="下载", command=self.start_download, state="disabled"
        )
        self.download_btn.pack(side="left")
        ttk.Label(bar, textvariable=self.status_var).pack(side="left", padx=(12, 0))

        ttk.Label(frame, text="运行日志：").grid(row=3, column=0, sticky="w")
        self.log_text = scrolledtext.ScrolledText(frame, height=20, state="disabled")
        self.log_text.grid(row=4, column=0, columnspan=3, sticky="nsew", pady=(4, 0))

    def post(self, kind, *args):
        self.events.put((kind, args))

    def _poll_events(self):
        try:
            while True:
                kind, args = self.events.get_nowait()
                try:
                    getattr(self, f"_on_{kind}")(*args)
                except Exception as exc:
                    self._on_error(f"界面处理失败：{exc}")
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._poll_events)

    def _log(self, message):
        stamp = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _on_log(self, message):
        self._log(message)

    def _on_status(self, message):
        self.status_var.set(message)

    def _on_error(self, message):
        self._log(message)
        self.status_var.set("出错")
        self._set_busy(False)
        messagebox.showerror("错误", message)

    def _set_busy(self, busy):
        self.busy = busy
        self.parse_btn.configure(state="disabled" if busy else "normal")
        can_download = bool(self.video_url) and not busy
        self.download_btn.configure(state="normal" if can_download else "disabled")
        self.root.configure(cursor="watch" if busy else "")

    def choose_output(self):
        initial = self.output_var.get().strip()
        kwargs = {"defaultextension": ".mp4", "filetypes": [("视频文件", "*.mp4"), ("所有文件", "*.*")]}
        if initial:
            kwargs["initialfile"] = Path(initial).name
            kwargs["initialdir"] = str(Path(initial).parent)
        path = filedialog.asksaveasfilename(title="选择保存位置", **kwargs)
        if path:
            self.output_var.set(path)

    def start_parse(self):
        if self.busy:
            return

        main_url = self.url_var.get().strip()
        if not main_url:
            messagebox.showwarning("提示", "请先输入视频页面网址。")
            return

        self.video_url = None
        self.session = None
        self._set_busy(True)
        self._on_status("正在启动浏览器...")
        self._log(f"开始解析：{main_url}")
        threading.Thread(target=self._parse_worker, args=(main_url,), daemon=True).start()

    def _parse_worker(self, main_url):
        try:
            html = self._get_page_html(main_url)
            token = extract_token_from_html(html)
            if not token:
                raise RuntimeError("未能从网页内容中提取 token，页面可能未加载完成或需要人工验证。")

            self.post("log", f"token：{token}")
            playlist_url = build_playlist_m3u8_url(token)
            headers = build_headers(main_url)
            session = requests.Session()
            session.headers.update(headers)
            session.trust_env = False

            self.post("status", "正在获取清晰度列表...")
            _, playlist_text = fetch_video_m3u8(playlist_url, headers, session)
            video_url = get_best_stream(playlist_text, base_url=playlist_url)
            if not video_url:
                raise RuntimeError("未能解析出视频 m3u8 地址。")

            self.post("log", f"最高清晰度 m3u8：{video_url}")
            self.post("status", "正在获取视频播放列表...")
            video_url, video_text = fetch_video_m3u8(video_url, headers, session)
            self.post("log", f"视频播放列表获取成功，共 {len(video_text):,} 字符")
            self.post("parsed", main_url, video_url, session)
        except Exception as exc:
            self.post("error", f"解析失败：{exc}")

    def _get_page_html(self, main_url):
        try:
            ensure_overseas_connection(log=lambda message: self.post("log", message))
            self.post("log", "正在打开 Chromium（有头模式）...")
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=False)
                try:
                    page = browser.new_page()
                    try:
                        page.goto(main_url, wait_until="domcontentloaded", timeout=60_000)
                    except PlaywrightTimeoutError:
                        self.post("log", "页面加载超时，继续尝试读取已加载内容...")

                    deadline = time.time() + TOKEN_WAIT_SECONDS
                    last_notice = 0
                    html = ""
                    while time.time() < deadline:
                        if not browser.is_connected():
                            raise RuntimeError("浏览器窗口已关闭。")
                        html = page.content()
                        if extract_token_from_html(html):
                            break
                        now = time.time()
                        if now - last_notice >= 10:
                            self.post("status", "等待页面加载 token；如出现验证，请在浏览器中完成...")
                            last_notice = now
                        page.wait_for_timeout(500)
                    return html
                finally:
                    browser.close()
        finally:
            stop_clash(log=lambda message: self.post("log", message))

    def _on_parsed(self, main_url, video_url, session):
        if self.main_url and self.main_url != main_url:
            removed = clear_segments(SEGMENT_DIR)
            if removed:
                self._log(f"页面网址已切换，清理旧片段 {removed} 个")

        self.main_url = main_url
        self.video_url = video_url
        self.session = session

        current_output = self.output_var.get().strip()
        if not current_output or current_output == self.auto_output:
            derived = str(self._default_output_path(main_url))
            self.output_var.set(derived)
            self.auto_output = derived

        self._log("解析完成，可以点击“下载”。")
        self._on_status("解析完成")
        self._set_busy(False)

    def _default_output_path(self, main_url):
        slug = Path(urlparse(main_url).path.rstrip("/")).name or "video"
        invalid = '<>:"/\\|?*'
        slug = "".join("_" if char in invalid else char for char in slug)
        return BASE_DIR / f"{slug}.mp4"

    def _output_path(self):
        raw = self.output_var.get().strip()
        if not raw:
            messagebox.showwarning("提示", "请填写保存文件名。")
            return None

        output = Path(raw).expanduser()
        if not output.is_absolute():
            output = BASE_DIR / output
        if output == SEGMENT_DIR or SEGMENT_DIR in output.parents:
            messagebox.showwarning("提示", "输出文件不能保存在 segments 目录中。")
            return None
        return output

    def start_download(self):
        if self.busy or not self.video_url or not self.session:
            return

        output = self._output_path()
        if output is None:
            return

        self._set_busy(True)
        self._on_status("正在获取分段列表...")
        self._log(f"开始下载，输出文件：{output}")
        threading.Thread(target=self._download_worker, args=(output,), daemon=True).start()

    def _download_worker(self, output):
        try:
            base, segments = parse_m3u8(self.video_url, self.session)
            if not segments:
                raise RuntimeError("视频播放列表中没有找到任何分段。")

            self.post("log", f"共 {len(segments)} 个分段，开始下载到 {SEGMENT_DIR}")
            failed = download_segments(
                segments,
                base,
                SEGMENT_DIR,
                self.session,
                progress=lambda message: self.post("log", message),
            )

            if failed:
                self.post("status", f"有 {len(failed)} 个分段下载失败")
                self.post("missing", failed, output)
            else:
                self.post("merge", output)
        except Exception as exc:
            self.post("error", f"下载失败：{exc}")

    def _on_missing(self, failed, output):
        self._log(f"缺失分段：{', '.join(failed)}")
        preview = "\n".join(failed[:15])
        if len(failed) > 15:
            preview += f"\n...（共 {len(failed)} 个）"
        message = (
            "以下分段最终下载失败：\n\n"
            f"{preview}\n\n"
            "是否忽略这些缺失分段，直接合并已下载的部分？\n"
            "选择“否”会保留已下载分段，方便稍后点击“下载”补齐。"
        )
        if messagebox.askyesno("分段缺失", message):
            self._on_status("正在合并...")
            threading.Thread(target=self._merge_worker, args=(output,), daemon=True).start()
        else:
            self._on_status("已保留已下载分段，可稍后重试")
            self._log("用户取消合并，已下载分段保留在 segments 目录。")
            self._set_busy(False)

    def _on_merge(self, output):
        self._on_status("正在合并...")
        threading.Thread(target=self._merge_worker, args=(output,), daemon=True).start()

    def _merge_worker(self, output):
        try:
            concat_ts(
                SEGMENT_DIR,
                output,
                progress=lambda message: self.post("log", message),
            )
            removed = clear_segments(SEGMENT_DIR)
            self.post("merged", output, removed)
        except Exception as exc:
            self.post("error", f"合并失败：{exc}")

    def _on_merged(self, output, removed):
        size = Path(output).stat().st_size
        self._log(f"已合并：{output}（{size:,} bytes）")
        self._log(f"已清理 segments 中的 {removed} 个文件")
        self._on_status("下载完成")
        self._set_busy(False)
        messagebox.showinfo("完成", f"视频已保存：\n{output}")


def main():
    root = tk.Tk()
    MissAvApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
