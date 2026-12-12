import json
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

from browser import BrowserSession
from clash import ensure_overseas_connection
from dl import clear_segments, concat_ts, download_segments, parse_m3u8
from parse import (
    build_headers,
    build_playlist_m3u8_url,
    extract_token_from_html,
    fetch_video_m3u8,
    get_best_stream,
    normalize_token,
)


if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent


class MissAvApp:
    def __init__(self, root):
        self.root = root
        self.root.title("MissAV 视频下载器")
        self.root.geometry("900x600")
        self.root.minsize(760, 480)

        self.events = queue.Queue()
        self.busy = False
        self.main_url = None
        self.resolved_token = None
        self.video_url = None
        self.session = None
        self.task_dir = None
        self.segment_dir = None
        self.auto_output = ""
        self.downloading = False
        self.stop_event = threading.Event()
        self.browser_session = BrowserSession(
            log=lambda message: self.post("log", message)
        )
        self.page_opened = False

        self.url_var = tk.StringVar()
        self.token_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.status_var = tk.StringVar(value="等待 Token")

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_events)

    def _build_ui(self):
        frame = ttk.Frame(self.root, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(5, weight=1)

        ttk.Label(frame, text="页面网址：").grid(row=0, column=0, sticky="w")
        self.url_entry = ttk.Entry(frame, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=(6, 6))
        self.url_entry.bind("<Return>", lambda _event: self.open_page())
        self.open_btn = ttk.Button(frame, text="打开网页", command=self.open_page)
        self.open_btn.grid(row=0, column=2, sticky="ew", padx=(0, 6))
        self.parse_btn = ttk.Button(
            frame, text="读取 Token", command=self.start_parse, state="disabled"
        )
        self.parse_btn.grid(row=0, column=3, sticky="ew")

        ttk.Label(frame, text="Token：").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.token_entry = ttk.Entry(frame, textvariable=self.token_var)
        self.token_entry.grid(row=1, column=1, sticky="ew", padx=(6, 6), pady=(8, 0))
        self.token_entry.bind("<Return>", lambda _event: self.use_token())
        self.use_token_btn = ttk.Button(
            frame, text="直接使用", command=self.use_token
        )
        self.use_token_btn.grid(row=1, column=2, sticky="ew", padx=(0, 6), pady=(8, 0))
        self.load_btn = ttk.Button(frame, text="载入 JSON", command=self.load_json)
        self.load_btn.grid(row=1, column=3, sticky="ew", pady=(8, 0))

        self.url_entry.bind("<KeyRelease>", self._invalidate_video)
        self.token_entry.bind("<KeyRelease>", self._invalidate_video)

        ttk.Label(frame, text="保存文件：").grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(frame, textvariable=self.output_var).grid(
            row=2, column=1, sticky="ew", padx=(6, 6), pady=(8, 0)
        )
        ttk.Button(frame, text="浏览...", command=self.choose_output).grid(
            row=2, column=2, columnspan=2, sticky="ew", pady=(8, 0)
        )

        bar = ttk.Frame(frame)
        bar.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(10, 8))
        self.download_btn = ttk.Button(
            bar, text="下载", command=self.start_download, state="disabled"
        )
        self.download_btn.pack(side="left", padx=(0, 6))
        self.stop_btn = ttk.Button(
            bar, text="停止", command=self.stop_download, state="disabled"
        )
        self.stop_btn.pack(side="left", padx=(0, 6))
        self.merge_btn = ttk.Button(
            bar, text="合并", command=self.start_merge, state="disabled"
        )
        self.merge_btn.pack(side="left")
        ttk.Label(bar, textvariable=self.status_var).pack(side="left", padx=(12, 0))

        ttk.Label(frame, text="运行日志：").grid(row=4, column=0, sticky="w")
        self.log_text = scrolledtext.ScrolledText(frame, height=20, state="disabled")
        self.log_text.grid(row=5, column=0, columnspan=4, sticky="nsew", pady=(4, 0))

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
        self.downloading = False
        self.stop_event.set()
        self._set_busy(False)
        messagebox.showerror("错误", message)

    def _set_busy(self, busy):
        self.busy = busy
        self.open_btn.configure(state="disabled" if busy else "normal")
        can_read_token = self.page_opened and not busy
        self.parse_btn.configure(state="normal" if can_read_token else "disabled")
        self.use_token_btn.configure(state="disabled" if busy else "normal")
        self.load_btn.configure(state="disabled" if busy else "normal")
        entry_state = "disabled" if busy else "normal"
        self.url_entry.configure(state=entry_state)
        self.token_entry.configure(state=entry_state)
        can_download = bool(self.video_url) and not busy
        self.download_btn.configure(state="normal" if can_download else "disabled")
        can_stop = self.downloading and not self.stop_event.is_set()
        self.stop_btn.configure(state="normal" if can_stop else "disabled")
        can_merge = not busy and self._has_segments()
        self.merge_btn.configure(state="normal" if can_merge else "disabled")
        self.root.configure(cursor="watch" if busy else "")

    def choose_output(self):
        initial = self.output_var.get().strip()
        kwargs = {"defaultextension": ".mp4", "filetypes": [("视频文件", "*.mp4"), ("所有文件", "*.*")]}
        if initial:
            kwargs["initialfile"] = Path(initial).name
            kwargs["initialdir"] = str(Path(initial).parent)
        elif self.task_dir:
            kwargs["initialdir"] = str(self.task_dir)
        path = filedialog.asksaveasfilename(title="选择保存位置", **kwargs)
        if path:
            self.output_var.set(path)

    def _input_url(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("提示", "请先输入视频页面网址。")
            return None
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
            self.url_var.set(url)
        return url

    def _input_token(self):
        token = normalize_token(self.token_var.get())
        if not token:
            messagebox.showwarning("提示", "请输入有效的视频 Token。")
            return None
        self.token_var.set(token)
        return token

    def _invalidate_video(self, _event=None):
        if self.busy or not self.video_url:
            return

        url = self.url_var.get().strip()
        if url and not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        token = normalize_token(self.token_var.get())
        if url == self.main_url and token == self.resolved_token:
            return

        self.video_url = None
        self.session = None
        self._on_status("网址或 Token 已修改，请重新获取")
        self._log("网址或 Token 已修改，已清除当前 m3u8")
        self._set_busy(False)

    def open_page(self):
        if self.busy:
            return

        url = self._input_url()
        if not url:
            return

        self.page_opened = False
        self.video_url = None
        self.session = None
        self._set_busy(True)
        self._on_status("正在打开网页...")
        self._log(f"正在打开网页：{url}")
        threading.Thread(
            target=self._open_page_worker, args=(url,), daemon=True
        ).start()

    def _open_page_worker(self, url):
        try:
            ensure_overseas_connection(log=lambda message: self.post("log", message))
            page_url = self.browser_session.open(url)
            self.post("page_opened", page_url)
        except Exception as exc:
            self.post("page_open_failed", f"打开网页失败：{exc}")

    def _on_page_opened(self, page_url):
        self.page_opened = True
        if page_url:
            self._log(f"网页已打开：{page_url}")
        self._on_status("网页已打开，请进入正式视频页面后点击“读取 Token”")
        self._set_busy(False)

    def _on_page_open_failed(self, message):
        self.page_opened = False
        self._on_error(message)

    def use_token(self):
        if self.busy:
            return

        main_url = self._input_url()
        if not main_url:
            return
        token = self._input_token()
        if not token:
            return

        self.video_url = None
        self.session = None
        self._set_busy(True)
        self._on_status("正在使用 Token 获取视频...")
        self._log("使用直接输入的 Token")
        threading.Thread(
            target=self._use_token_worker,
            args=(main_url, token),
            daemon=True,
        ).start()

    def _use_token_worker(self, main_url, token):
        try:
            info_path = self._save_task_info(main_url, token)
            self.post("log", f"任务信息已保存：{info_path}")
            video_url, session = self._resolve_video(main_url, token)
            self.post("token_ready", main_url, token, video_url, session)
        except Exception as exc:
            self.post("error", f"Token 解析失败：{exc}")

    def _on_token_ready(self, main_url, token, video_url, session):
        self.url_var.set(main_url)
        self.token_var.set(token)
        self._on_parsed(main_url, video_url, session)
        self._on_status("Token 已就绪，下载待命")

    def start_parse(self):
        if self.busy:
            return

        if not self.page_opened:
            messagebox.showwarning(
                "提示",
                "请先点击“打开网页”，并进入正式视频页面。",
            )
            return

        self.video_url = None
        self.session = None
        self._set_busy(True)
        self._on_status("正在读取网页 Token...")
        self._log("开始从当前网页读取 Token")
        threading.Thread(target=self._parse_worker, daemon=True).start()

    def _parse_worker(self):
        result = None
        error = None
        try:
            html, page_url = self.browser_session.read_html()
            main_url = (
                page_url
                if page_url and page_url != "about:blank"
                else self.url_var.get().strip()
            )
            if not main_url:
                raise RuntimeError("无法获取当前页面地址。")

            token = extract_token_from_html(html)
            if not token:
                raise RuntimeError(
                    "当前页面没有找到 Token，请确认已经进入正式视频页面。"
                )

            self.post("log", f"解析页面：{main_url}")
            self.post("log", f"token：{token}")
            info_path = self._save_task_info(main_url, token)
            self.post("log", f"任务信息已保存：{info_path}")
            video_url, session = self._resolve_video(main_url, token)
            result = (main_url, token, video_url, session)
        except Exception as exc:
            error = str(exc)
        finally:
            try:
                self.browser_session.close()
                self.post("log", "已关闭 Chromium")
            except Exception as exc:
                self.post("log", f"关闭 Chromium 失败：{exc}")
            self.post("parse_finished", result, error)

    def _resolve_video(self, main_url, token):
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
        return video_url, session

    def _on_parse_finished(self, result, error):
        self.page_opened = False
        try:
            if error is not None:
                self._on_error(f"读取 Token 失败：{error}")
            else:
                main_url, token, video_url, session = result
                self.url_var.set(main_url)
                self.token_var.set(token)
                self._on_parsed(main_url, video_url, session)
        finally:
            messagebox.showinfo(
                "请处理 Clash Party",
                "解析已结束。\n\n"
                "请现在退出 Clash Party，或将其切换到非全局模式（规则/直连）。\n"
                "完成后点击“确定”。",
            )

    def _on_parsed(self, main_url, video_url, session):
        self.main_url = main_url
        self.resolved_token = normalize_token(self.token_var.get())
        self.video_url = video_url
        self.session = session
        self.task_dir = self._task_dir(main_url)
        self.segment_dir = self.task_dir / "segments"

        current_output = self.output_var.get().strip()
        if not current_output or current_output == self.auto_output:
            derived = str(self._default_output_path(main_url))
            self.output_var.set(derived)
            self.auto_output = derived

        self._log(f"下载目录：{self.task_dir}")
        self._log("m3u8 已就绪，可以点击“下载”。")
        self._on_status("下载待命")
        self._set_busy(False)

    @staticmethod
    def _url_slug(main_url):
        slug = Path(urlparse(main_url).path.rstrip("/")).name or "video"
        if slug in (".", ".."):
            slug = "video"
        invalid = '<>:"/\\|?*'
        return "".join("_" if char in invalid else char for char in slug)

    def _task_dir(self, main_url):
        return BASE_DIR / self._url_slug(main_url)

    def _default_output_path(self, main_url):
        slug = self._url_slug(main_url)
        return self._task_dir(main_url) / f"{slug}.mp4"

    def _save_task_info(self, main_url, token):
        slug = self._url_slug(main_url)
        path = self._task_dir(main_url) / f"{slug}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"main_url": main_url, "token": token}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    def _output_path(self):
        raw = self.output_var.get().strip()
        if not raw:
            messagebox.showwarning("提示", "请填写保存文件名。")
            return None

        output = Path(raw).expanduser()
        if not output.is_absolute():
            output = BASE_DIR / output
        if self.segment_dir and (
            output == self.segment_dir or self.segment_dir in output.parents
        ):
            messagebox.showwarning("提示", "输出文件不能保存在 segments 目录中。")
            return None
        return output

    def load_json(self):
        if self.busy:
            return

        filename = filedialog.askopenfilename(
            title="载入任务信息",
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")],
        )
        if not filename:
            return

        self.video_url = None
        self.session = None
        self._set_busy(True)
        self._on_status("正在载入任务信息...")
        self._log(f"正在载入：{filename}")
        threading.Thread(
            target=self._load_json_worker, args=(Path(filename),), daemon=True
        ).start()

    def _load_json_worker(self, filename):
        try:
            info = json.loads(filename.read_text(encoding="utf-8"))
            if not isinstance(info, dict):
                raise ValueError("JSON 内容格式不正确。")

            main_url = str(info.get("main_url", "")).strip()
            token = normalize_token(info.get("token"))
            if not main_url:
                raise ValueError("JSON 中缺少 main_url。")
            if not token:
                raise ValueError("JSON 中缺少有效的 token。")

            self.post("log", f"载入页面：{main_url}")
            video_url, session = self._resolve_video(main_url, token)
            self.post("json_loaded", main_url, token, video_url, session)
        except Exception as exc:
            self.post("load_failed", f"载入 JSON 失败：{exc}")

    def _on_json_loaded(self, main_url, token, video_url, session):
        self.url_var.set(main_url)
        self.token_var.set(token)
        self._on_parsed(main_url, video_url, session)
        self._on_status("JSON 载入完成，下载待命")

    def start_download(self):
        if self.busy or not self.video_url or not self.session:
            return

        output = self._output_path()
        if output is None:
            return

        self.stop_event.clear()
        self.downloading = True
        self._set_busy(True)
        self._on_status("正在获取分段列表...")
        self._log(f"开始下载，输出文件：{output}")
        threading.Thread(target=self._download_worker, args=(output,), daemon=True).start()

    def _has_segments(self):
        return bool(
            self.segment_dir
            and self.segment_dir.exists()
            and any(self.segment_dir.glob("*.ts"))
        )

    def start_merge(self):
        if self.busy or not self._has_segments():
            return

        output = self._output_path()
        if output is None:
            return

        self.stop_event.clear()
        self.downloading = True
        self._set_busy(True)
        self._on_status("正在合并...")
        self._log(f"开始手动合并 {self.segment_dir} 中的分段")
        threading.Thread(
            target=self._merge_worker, args=(output, False), daemon=True
        ).start()

    def _download_worker(self, output):
        try:
            if self.stop_event.is_set():
                self.post("download_stopped")
                return

            base, segments = parse_m3u8(self.video_url, self.session)
            if not segments:
                raise RuntimeError("视频播放列表中没有找到任何分段。")
            if self.stop_event.is_set():
                self.post("download_stopped")
                return

            self.post("log", f"共 {len(segments)} 个分段，开始下载到 {self.segment_dir}")
            failed = download_segments(
                segments,
                base,
                self.segment_dir,
                self.session,
                progress=lambda message: self.post("log", message),
                stop_event=self.stop_event,
            )

            if self.stop_event.is_set():
                self.post("download_stopped")
            elif failed:
                self.post("status", f"有 {len(failed)} 个分段下载失败")
                self.post("missing", failed, output)
            else:
                self.post("merge", output)
        except Exception as exc:
            if self.stop_event.is_set():
                self.post("download_stopped")
            else:
                self.post("error", f"下载失败：{exc}")

    def stop_download(self):
        if not self.downloading or self.stop_event.is_set():
            return

        self.stop_event.set()
        self.stop_btn.configure(state="disabled")
        self._on_status("正在停止下载...")
        self._log("正在停止当前下载任务")

    def _on_download_stopped(self):
        self.downloading = False
        self._log("下载任务已停止，已下载分段会保留。")
        self._on_status("下载已停止")
        self._set_busy(False)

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
            self.downloading = False
            self._on_status("已保留已下载分段，可稍后重试")
            self._log(f"用户取消合并，已下载分段保留在 {self.segment_dir}。")
            self._set_busy(False)

    def _on_merge(self, output):
        if self.stop_event.is_set():
            self._on_download_stopped()
            return
        self._on_status("正在合并...")
        threading.Thread(target=self._merge_worker, args=(output,), daemon=True).start()

    def _merge_worker(self, output, cleanup=True):
        try:
            concat_ts(
                self.segment_dir,
                output,
                progress=lambda message: self.post("log", message),
                stop_event=self.stop_event,
            )
            if self.stop_event.is_set():
                Path(output).unlink(missing_ok=True)
                self.post("download_stopped")
                return
            removed = clear_segments(self.segment_dir) if cleanup else 0
            self.post("merged", output, cleanup, removed)
        except Exception as exc:
            if self.stop_event.is_set():
                self.post("download_stopped")
            else:
                self.post("error", f"合并失败：{exc}")

    def _on_close(self):
        if self.downloading:
            self.stop_event.set()
            self._log("正在停止下载并退出程序")
        self.browser_session.shutdown()
        self.root.destroy()
        if self.downloading:
            os._exit(0)

    def _on_merged(self, output, cleanup, removed):
        size = Path(output).stat().st_size
        self._log(f"已合并：{output}（{size:,} bytes）")
        if cleanup:
            self._log(f"已清理任务目录中的 {removed} 个分段文件")
        else:
            self._log("手动合并完成，已保留分段文件")
        self.downloading = False
        self._on_status("合并完成")
        self._set_busy(False)
        messagebox.showinfo("完成", f"视频已保存：\n{output}")


def main():
    root = tk.Tk()
    MissAvApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
