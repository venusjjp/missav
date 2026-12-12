
import re
from urllib.parse import urljoin

import m3u8
import requests

UUID_PATTERN = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})",
    re.IGNORECASE,
)

# 匹配 <uuid>/seek/ 结构，返回 uuid
PATTERN = re.compile(UUID_PATTERN.pattern + r"/seek/", re.IGNORECASE)

TIMEOUT = 30


def extract_token_from_html(html):
    if not html:
        return None

    m = PATTERN.search(html.replace('\\/', '/'))
    return m.group(1) if m else None


def normalize_token(value):
    if not value:
        return None

    m = UUID_PATTERN.search(str(value).strip())
    return m.group(1) if m else None


def build_playlist_m3u8_url(token):
    return f"https://c.surrit.com/{token}/playlist.m3u8"


def build_headers(main_url: str) -> dict:
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
        "Referer": main_url,
    }


def get_best_stream(m3u8_text, base_url=None):
    playlist = m3u8.loads(m3u8_text, uri=base_url)

    # 非 master playlist（已经是单码率视频列表）：直接返回它本身
    if not playlist.playlists:
        return base_url

    # master playlist：按 (高度, 宽度, 带宽) 选最高
    best = max(
        playlist.playlists,
        key=lambda p: (
            p.stream_info.resolution[1] if p.stream_info.resolution else 0,
            p.stream_info.resolution[0] if p.stream_info.resolution else 0,
            p.stream_info.bandwidth or 0,
        ),
    )

    return urljoin(base_url, best.uri) if base_url else best.uri


def fetch_video_m3u8(m3u8_url, headers=None, session=None, timeout=TIMEOUT):
    """请求 m3u8，返回 (最终地址, 文本内容)。"""
    client = session or requests
    resp = client.get(m3u8_url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp.url, resp.text


if __name__ == '__main__':
    sample = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=1000000,RESOLUTION=640x360
360/video.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=5000000,RESOLUTION=1920x1080
1080/video.m3u8
"""
    print(get_best_stream(sample, "https://example.com/abc/playlist.m3u8"))
