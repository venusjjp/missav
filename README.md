# MissAV 视频下载器

一个简单的 Tkinter GUI 小工具：输入 missav.ws 视频页地址，解析最高清晰度 m3u8，下载分段并合并为视频文件。

## 安装

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
```

## 运行

```powershell
python app.py
```

## 打包（Windows，onedir）

先让 Playwright 把 Chromium 装进自身驱动目录，随后 PyInstaller 会把它一起打包：

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH=0
.\.venv\Scripts\python -m playwright install chromium
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean app.spec
```

构建结果位于 `dist\app\`。分发时需要拷贝整个 `app` 文件夹（包含 `app.exe` 和
`_internal`），不能只拷贝 `app.exe`。

## 使用

1. 输入视频页面地址，例如 `https://missav.ws/dm16/cn/ssis-698-uncensored-leak`。
2. 点击“解析”。程序会先访问 Google 的 `generate_204` 检查海外网络；若不可用，会自动启动
   `C:\Program Files\Clash Party\Clash Party.exe`，等待连接恢复后再打开有头模式的 Chromium。
3. 成功读取网页 HTML 后，程序会强制关闭 Clash Party；后续获取 m3u8 和下载视频不再使用代理。
4. 选择保存位置，点击“下载”。
5. 若有分段下载失败，程序会列出失败的文件名并询问是否忽略缺失继续合并。
6. 合并成功后会自动删除 `segments` 目录中的分段文件。

网络检查、Clash Party 启动和关闭逻辑位于 `clash.py`。相关异常会通过弹窗提示。

分段下载失败时选择“否”，已下载的分段会保留；再次点击“下载”会跳过已有分段并重试失败项。
