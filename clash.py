"""Clash Party 连接检查、启动和关闭。"""

import subprocess
import time
from pathlib import Path

import psutil
import requests


CLASH_PATH = Path(r"C:\Program Files\Clash Party\Clash Party.exe")
CLASH_IMAGE = "Clash Party.exe"
CHECK_URL = "https://www.google.com/generate_204"


def check_overseas_connection(timeout=5):
    """能正常访问 Google 的 generate_204 即认为海外网络可用。"""
    try:
        resp = requests.get(CHECK_URL, timeout=timeout, allow_redirects=False)
        return resp.status_code == 204
    except requests.RequestException:
        return False


def is_clash_running():
    return bool(_clash_processes())


def _clash_processes():
    processes = []
    for proc in psutil.process_iter(["name"]):
        try:
            if (proc.info.get("name") or "").lower() == CLASH_IMAGE.lower():
                processes.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return processes


def start_clash():
    """Clash Party 未运行时启动它；已在运行则直接复用。"""
    if is_clash_running():
        return None
    if not CLASH_PATH.is_file():
        raise FileNotFoundError(f"未找到 Clash Party：{CLASH_PATH}")
    return subprocess.Popen([str(CLASH_PATH)], cwd=str(CLASH_PATH.parent))


def stop_clash(log=print):
    """强制关闭 Clash Party，返回本次是否确实关闭了进程。"""
    processes = _clash_processes()
    if not processes:
        log("Clash Party 未运行")
        return False

    targets = []
    seen = set()
    for proc in processes:
        try:
            group = [proc] + proc.children(recursive=True)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            group = [proc]
        for item in group:
            if item.pid not in seen:
                seen.add(item.pid)
                targets.append(item)

    for proc in targets:
        try:
            proc.kill()
        except psutil.NoSuchProcess:
            pass
        except psutil.AccessDenied as exc:
            raise RuntimeError(f"关闭 Clash Party 失败：{exc}") from exc

    _, alive = psutil.wait_procs(targets, timeout=5)
    if alive:
        raise RuntimeError("关闭 Clash Party 失败：进程仍在运行")

    log("已关闭 Clash Party")
    return True


def ensure_overseas_connection(log=print, check_timeout=5,
                              startup_timeout=45, interval=2):
    """确保海外网站可访问；必要时启动 Clash Party 并等待连接建立。"""
    log("检查海外网站连接...")
    if check_overseas_connection(timeout=check_timeout):
        log("海外网站连接正常")
        return

    log("海外网站连接失败，正在启动 Clash Party...")
    start_clash()

    deadline = time.time() + startup_timeout
    while time.time() < deadline:
        time.sleep(interval)
        if check_overseas_connection(timeout=check_timeout):
            log("Clash Party 已建立海外连接")
            return
        log("等待 Clash Party 建立连接...")

    raise RuntimeError(
        "无法连接海外网站。请确认 Clash Party 已登录并启用系统代理后重试。\n"
        f"安装路径：{CLASH_PATH}"
    )
