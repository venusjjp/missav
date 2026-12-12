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

## 全部在venv下打包

```cd D:\python_project\missav
python -m venv .venv

.\.venv\Scripts\python -m pip install --upgrade pip

.\.venv\Scripts\python -m pip install -r requirements.txt pyinstaller

$env:PLAYWRIGHT_BROWSERS_PATH=0
$env:PLAYWRIGHT_DOWNLOAD_HOST="https://cdn.npmmirror.com/binaries/playwright"     # 设置镜像

.\.venv\Scripts\python -m playwright install chromium

.\.venv\Scripts\python -m PyInstaller --noconfirm --clean app.spec

```



## 使用

1. 输入视频页面地址，例如 `https://missav.ws/dm16/cn/ssis-698-uncensored-leak`。
2. 点击“打开网页”。程序会先访问 Google 的 `generate_204` 检查海外网络；若不可用，会自动启动
   `C:\Program Files\Clash Party\Clash Party.exe`，等待连接恢复后再打开有头模式的 Chromium。
   浏览器会保持打开，供你完成 Cloudflare 验证或手动进入正式视频页面。
3. 在浏览器中确认已经进入正式视频页面后，点击“解析”。程序会读取浏览器当前活动页面的内容，
   不再自动跳转或等待验证完成。
4. 解析结束后（无论成功与否），程序会自动关闭 Chromium，先显示“解析完成，可以点击下载”或
   解析错误弹窗，随后提醒你手动退出 Clash Party，或将其切换到非全局模式（规则/直连）；点击“确定”后继续。
5. 解析成功后会生成以页面网址最后一段命名的任务目录，例如
   `hndb-259-uncensored-leak\`。目录中保存 `hndb-259-uncensored-leak.json` 和默认视频文件，
   下载分段也保存在该目录的 `segments\` 子目录中。
6. 选择保存位置，点击“下载”。也可以点击“载入 JSON”，选择之前保存的任务 JSON；程序会直接用
   其中的 `main_url` 和 `token` 重新获取 m3u8，成功后进入下载待命状态。
7. 下载过程中可以点击“停止”终止当前任务；已下载的分段会保留，便于下次继续。
8. 存在已下载分段时，可以点击“合并”手动合并当前任务 `segments\` 中的片段。手动合并不会
   删除这些片段。
9. 若有分段下载失败，程序会列出失败的文件名并询问是否忽略缺失继续合并。
10. 全部下载完成后的自动合并成功后，会删除任务目录中 `segments\` 子目录里的分段文件。

关闭主窗口时，如果仍在下载，程序会先停止下载任务再退出。

网络检查与 Clash Party 启动逻辑位于 `clash.py`；浏览器会话由 `browser.py` 维护；退出 Clash Party
由用户手动完成。相关异常会通过弹窗提示。

分段下载失败时选择“否”，已下载的分段会保留；再次点击“下载”会跳过已有分段并重试失败项。
