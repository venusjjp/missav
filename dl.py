from pathlib import Path
from urllib.parse import urljoin
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import time
import requests


MAX_WORKERS = 16   # 并发线程数
MAX_RETRIES = 3    # 单个分片最多重试次数（不含首次）
RETRY_DELAY = 1.0  # 重试间隔（秒）
TIMEOUT = 30


# 1. 同步解析 m3u8
def parse_m3u8(playlist_url, session, timeout=TIMEOUT):
    """请求 master/media m3u8，返回 (base_url, segments)。"""
    r = session.get(playlist_url, timeout=timeout)
    r.raise_for_status()
    base = r.url
    segments = [
        line.strip()
        for line in r.text.splitlines()
        if line.strip() and not line.startswith("#")
    ]
    return base, segments


# 2. 线程池并发
def download_segments(segments, base, output_dir, session,
                      max_workers=MAX_WORKERS,
                      max_retries=MAX_RETRIES,
                      retry_delay=RETRY_DELAY,
                      timeout=TIMEOUT,
                      progress=None,
                      stop_event=None):
    """下载分片并返回失败的片段；停止时返回 None。"""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    failed = []
    report = progress or print

    def stopped():
        return stop_event is not None and stop_event.is_set()

    # 单个分片下载（带重试），闭包捕获 session / output_dir 等
    def download(i, seg):
        name = f"{i:05d}.ts"
        path = output_dir / name
        if path.exists() and path.stat().st_size > 0:
            return name, "exists", path.stat().st_size

        url = urljoin(base, seg)
        part = output_dir / f"{name}.part"
        last_err = None
        for attempt in range(max_retries + 1):
            if stopped():
                break
            try:
                resp = session.get(url, timeout=timeout)
                resp.raise_for_status()
                part.write_bytes(resp.content)
                part.replace(path)
                return name, "ok", len(resp.content)
            except Exception as e:
                last_err = e
                if attempt < max_retries:
                    if stop_event:
                        stop_event.wait(retry_delay)
                    else:
                        time.sleep(retry_delay)
        if stopped():
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            return name, "stopped", 0
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise last_err

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(download, i, s): f"{i:05d}.ts"
            for i, s in enumerate(segments)
        }
        pending = set(futures)
        done_count = 0
        while pending:
            if stopped():
                for future in pending:
                    future.cancel()
                report("下载已停止")
                return None
            done, pending = wait(
                pending, timeout=0.2, return_when=FIRST_COMPLETED
            )
            for fut in done:
                done_count += 1
                name = futures[fut]
                try:
                    _, status, size = fut.result()
                    report(
                        f"{done_count}/{len(segments)}  {name}  "
                        f"{status}  {size:,} bytes"
                    )
                except Exception as e:
                    failed.append(name)
                    report(
                        f"{done_count}/{len(segments)}  {name}  failed: {e}"
                    )

    if stopped():
        report("下载已停止")
        return None
    failed.sort()
    if failed:
        report(f"下载结束，失败 {len(failed)} 个片段：{', '.join(failed)}")
    else:
        report(f"下载结束，全部 {len(segments)} 个片段均已就绪")
    return failed


def concat_ts(segment_dir: Path, output_file: str, progress=None, stop_event=None):
    segment_dir = Path(segment_dir)
    segments = sorted(segment_dir.glob("*.ts"))
    if not segments:
        raise RuntimeError(f"{segment_dir} 中没有可合并的 .ts 片段")

    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    report = progress or print
    with output_file.open("wb") as out:
        for i, segment in enumerate(segments, 1):
            if stop_event is not None and stop_event.is_set():
                report("合并已停止")
                return None
            out.write(segment.read_bytes())
            if i == len(segments) or i % 20 == 0:
                report(f"合并中 {i}/{len(segments)}")

    report(f"合并完成：{output_file}（{output_file.stat().st_size:,} bytes）")
    return output_file


def clear_segments(segment_dir: Path):
    """删除 segments 目录中的所有文件；目录为空时一并删除。"""
    segment_dir = Path(segment_dir)
    if not segment_dir.exists():
        return 0

    count = 0
    for item in segment_dir.iterdir():
        if item.is_file():
            item.unlink()
            count += 1

    try:
        segment_dir.rmdir()
    except OSError:
        pass
    return count


def test1():
    from parse import build_headers, get_best_stream
    main_url = "https://missav.ws/dm16/cn/ssis-698-uncensored-leak"
    headers = build_headers(main_url)

    playlist_m3u8_url = "https://c.surrit.com/69f6101a-d535-400b-bbec-f7413457284f/playlist.m3u8"
    resp = requests.get(playlist_m3u8_url, headers=headers)
    print(resp.text)

    video_m3u8_url = get_best_stream(resp.text, playlist_m3u8_url)

    session = requests.Session()
    session.headers.update(headers)

    base, segments = parse_m3u8(video_m3u8_url, session)
    download_segments(segments, base, "segments", session)

    print("下载完成")


def test2():

    concat_ts(segment_dir=Path('segments'), output_file='ssis-698.mp4')


if __name__ == "__main__":
    test2()
