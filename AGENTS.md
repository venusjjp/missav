# Repository Guidelines

## Project Structure & Module Organization

This is a small Python/Tkinter desktop application.

- `app.py`: GUI, task state, JSON persistence, and workflow.
- `browser.py`: Playwright browser and page handling.
- `clash.py`: connectivity checks and Clash Party startup.
- `parse.py`: token extraction and m3u8 resolution.
- `dl.py`: downloading, stopping, merging, and cleanup.
- `app.spec`: PyInstaller build configuration.
- `requirements.txt`: dependencies.

No automated test suite or asset directory exists. Do not commit generated task folders, `segments/`, `.venv/`, `build/`, or `dist/`.

## Build, Test, and Development Commands

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python app.py
python -m py_compile app.py browser.py clash.py dl.py parse.py
```

Install dependencies and Chromium once. `python app.py` runs the GUI; the compile command checks syntax.

Build the distributable Windows folder with:

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH=0
.\.venv\Scripts\python -m PyInstaller --noconfirm --clean app.spec
```

Ship the entire `dist\app\` directory, not only `app.exe`.

## Coding Style & Naming Conventions

- Use Python 3 and four-space indentation.
- Keep imports grouped: standard library, third-party, then local modules.
- Use `PascalCase` for classes, `snake_case` for functions and variables, and `UPPER_SNAKE_CASE` for constants.
- Use `_on_*` for queue handlers and `*_worker` for background work.
- Update widgets from the Tkinter main thread; background threads call `post()`.
- Prefer small, direct changes without unnecessary abstractions.

No formatter, linter, type checker, or minimum line length is configured.

## Testing Guidelines

No test framework or coverage target is defined. Before submitting:

1. Run the compile command above.
2. Launch the GUI and exercise affected buttons and state transitions.
3. For parser or downloader changes, use a valid token and network connection.
4. Confirm stop, manual merge, automatic merge, and JSON loading still work.

If tests are added, use `tests/test_<module>.py` with `pytest`; keep network cases optional.

## Commit & Pull Request Guidelines

Existing commits use short Chinese subjects, for example `打开网页和解析分开，手工退出clash party`. Continue with a concise imperative-style summary.

Pull requests should explain the user-visible change, list verification, and link related issues. Include a UI screenshot when relevant and note network, token, or packaging impact.

## Security & Configuration Tips

Task JSON files contain `main_url` and `token`. Do not commit media, task JSON, generated folders, or credentials. Do not change the user's proxy configuration automatically.
