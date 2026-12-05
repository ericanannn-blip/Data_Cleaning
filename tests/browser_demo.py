"""Real production-process/browser acceptance check, using synthetic files.

Run: python tests/browser_demo.py
Optional screenshots: python tests/browser_demo.py --screenshots test-results
This starts an isolated server and verifies a real process restart, not just a
second TestClient instance. It never writes demo uploads into the repository.
"""

import argparse
from io import BytesIO
import json
import os
from pathlib import Path
import re
import socket
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

import httpx
from PIL import Image
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parent.parent
TOKEN = "synthetic-browser-acceptance-token-12345"
CSV = b"sensor,measurement\n001,22\n002,25\n"


def sample_png():
    output = BytesIO()
    Image.new("RGB", (8, 12), (31, 112, 84)).save(output, format="PNG")
    return output.getvalue()


def start_server(port, data_dir, log):
    environment = {**os.environ, "PORT": str(port), "APP_DATA_DIR": str(data_dir),
                   "DATABASE_PATH": str(data_dir / "app.db"), "UPLOAD_DIR": str(data_dir / "raw"),
                   "MAX_FILE_BYTES": str(1024 * 1024), "APP_ENV": "production", "API_TOKEN": TOKEN}
    process = subprocess.Popen([sys.executable, "-m", "backend"], cwd=ROOT, env=environment, stdout=log, stderr=log)
    try:
        with httpx.Client(trust_env=False, timeout=1) as client:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("Production server exited; inspect the server log.")
                try:
                    if client.get(f"http://127.0.0.1:{port}/health").status_code == 200:
                        return process
                except httpx.TransportError:
                    pass
                time.sleep(.1)
        raise RuntimeError("Server readiness timed out.")
    except BaseException:
        stop_server(process)
        raise


def stop_server(process):
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def authorize(page):
    page.locator("#open-authentication").click()
    page.locator("#api-token").fill(TOKEN)
    page.locator("#apply-api-token").click()
    expect(page.locator("#upload-feedback")).to_contain_text("访问令牌已验证")
    expect(page.locator("#list-error")).to_be_hidden()
    page.locator("#close-upload").click()


def download(page, label):
    with page.expect_download() as result:
        page.get_by_role("link", name=label, exact=True).click()
    item = result.value
    return item.suggested_filename, Path(item.path()).read_bytes()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        data_dir = Path(temporary)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        with (data_dir / "server.log").open("w+") as log:
            process = start_server(port, data_dir, log)
            try:
                with sync_playwright() as playwright:
                    # Use a preinstalled Chromium when available; otherwise use
                    # the browser installed by `python -m playwright install`.
                    executable = os.getenv("CHROMIUM_PATH") or shutil.which("chromium")
                    browser = playwright.chromium.launch(executable_path=executable)
                    page = browser.new_page(viewport={"width": 1440, "height": 1100})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(url)
                    expect(page.locator("#empty-title")).to_have_text("输入访问令牌后查看文件")
                    authorize(page)
                    expect(page.locator("#empty-title")).to_have_text("还没有文件")
                    page.locator("#open-upload").click()
                    expect(page.locator("#upload-button")).to_be_disabled()
                    page.locator("#mapping-input").set_input_files({
                        "name": "mapping.json", "mimeType": "application/json",
                        "buffer": json.dumps({"other.txt": "renamed.txt"}).encode(),
                    })
                    samples = [
                        {"name": "notes.dat", "mimeType": "application/octet-stream", "buffer": b"synthetic plain text"},
                        {"name": "measurements.dat", "mimeType": "application/octet-stream", "buffer": CSV},
                        {"name": "signature.dat", "mimeType": "application/octet-stream", "buffer": sample_png()},
                        {"name": "empty.dat", "mimeType": "application/octet-stream", "buffer": b""},
                        {"name": "other.txt", "mimeType": "text/plain", "buffer": b"arbitrary extension"},
                        {"name": "oversize.dat", "mimeType": "application/octet-stream", "buffer": b"a" * (1024 * 1024 + 1)},
                    ]
                    page.locator("#file-input").set_input_files(samples)
                    expect(page.locator("#selected-files li")).to_have_count(6)
                    expect(page.locator("#selected-files")).to_contain_text("renamed.txt")
                    expect(page.locator(".queue-error")).to_contain_text("上限")
                    page.locator("#upload-button").click()
                    expect(page.locator("#upload-feedback")).to_contain_text("已保存 5 个文件")
                    expect(page.locator("#upload-error-list")).to_contain_text("oversize.dat")
                    expect(page.locator("#selected-files li")).to_have_count(1)
                    expect(page.locator("#upload-button")).to_be_disabled()
                    page.locator("#clear-selection").click()
                    page.locator("#close-upload").click()
                    expect(page.locator("#results-body tr")).to_have_count(5)
                    expect(page.locator("#results-body")).to_contain_text("PNG")
                    expect(page.locator("#results-body")).to_contain_text("CSV")

                    with page.expect_request(re.compile(r"/files\?.*q=measurements(?:&|$)")):
                        page.locator("#search").fill("measurements")
                    expect(page.locator("#results-body tr")).to_have_count(1)
                    expect(page.locator("#results-body")).to_contain_text("measurements.dat")
                    page.get_by_role("button", name="查看 measurements.dat").click()
                    expect(page.locator("#detail-title")).to_have_text("measurements.dat")
                    page.get_by_role("button", name="预览原件", exact=True).click()
                    expect(page.locator("#detail-body pre").filter(has_text="sensor,measurement").first).to_be_visible()
                    assert download(page, "下载原件") == ("measurements.dat", CSV)
                    assert download(page, "按格式下载") == ("measurements.csv", CSV)
                    filename, schema = download(page, "下载 Schema")
                    expect(page.locator("#detail-dialog")).to_be_visible()
                    assert filename.endswith(".json"), filename
                    assert "measurement" in json.dumps(json.loads(schema)), schema
                    page.locator("#close-dialog").click()

                    page.route("**/files/*/analysis", lambda route: route.abort())
                    page.get_by_role("button", name="查看 measurements.dat").click()
                    expect(page.locator("#detail-body")).to_contain_text("分析读取失败")
                    assert download(page, "下载原件") == ("measurements.dat", CSV)
                    page.unroute("**/files/*/analysis")
                    page.get_by_role("button", name="刷新分析").click()
                    expect(page.locator("#detail-body")).to_contain_text("measurement")
                    page.locator("#close-dialog").click()

                    page.locator("#tab-structure").click()
                    page.locator("#schema-group-search").fill("csv")
                    page.locator("#schema-group-list button").first.click()
                    page.locator("#schema-file-list").get_by_role("button", name=re.compile("measurements.dat")).click()
                    expect(page.locator("#schema-inspector")).to_contain_text("measurement")
                    page.locator("#tab-taxonomy").click()
                    expect(page.locator("#taxonomy-cards button").first).to_be_visible()
                    page.locator(".taxonomy-file-section > summary").click()
                    page.locator("#taxonomy-file-select").select_option(label="measurements.dat")
                    expect(page.locator("#taxonomy-file-status")).to_contain_text(re.compile("尚未分类|尚未生成"))

                    page.locator("#tab-files").click()
                    page.locator("#search").fill("other.txt")
                    expect(page.locator("#results-body")).to_contain_text("renamed.txt")
                    page.get_by_role("button", name="查看 renamed.txt").click()
                    expect(page.locator("#detail-body")).to_contain_text("other.txt")
                    assert download(page, "下载原件") == ("renamed.txt", b"arbitrary extension")
                    page.locator("#close-dialog").click()
                    page.locator("#search").fill("")
                    page.locator("#type-filter").select_option("png")
                    expect(page.locator("#results-body tr")).to_have_count(1)
                    expect(page.locator("#results-body")).to_contain_text("signature.dat")
                    page.locator("#type-filter").select_option("all")
                    page.locator("#open-upload").click()
                    page.evaluate("""() => {
                      const transfer = new DataTransfer();
                      transfer.items.add(new File(['dragged text'], 'dropped.dat', {type: 'application/octet-stream'}));
                      document.getElementById('drop-zone').dispatchEvent(new DragEvent('drop', {dataTransfer: transfer, bubbles: true}));
                    }""")
                    expect(page.locator("#selected-files")).to_contain_text("dropped.dat")
                    page.locator("#upload-button").click()
                    expect(page.locator("#upload-feedback")).to_contain_text("已保存 1 个文件")
                    page.locator("#close-upload").click()
                    expect(page.locator("#results-body tr")).to_have_count(6)
                    if args.screenshots:
                        page.screenshot(path=str(args.screenshots / "desktop.png"), full_page=True)
                    page.route("**/files?*", lambda route: route.abort())
                    page.locator("#refresh-button").click()
                    expect(page.locator("#list-error")).to_be_visible()
                    expect(page.locator("#results-body tr")).to_have_count(6)
                    page.unroute("**/files?*")
                    page.locator("#refresh-button").click()
                    expect(page.locator("#list-error")).to_be_hidden()
                    page.set_viewport_size({"width": 390, "height": 844})
                    expect(page.locator("#open-upload")).to_be_visible()
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile page overflows horizontally"
                    page.get_by_role("button", name="查看 signature.dat").click()
                    expect(page.locator("#detail-title")).to_have_text("signature.dat")
                    page.get_by_role("button", name="预览原件", exact=True).click()
                    page.wait_for_function("document.querySelector('#detail-body img')?.naturalWidth === 8")
                    image = page.locator("#detail-body img")
                    expect(image).to_be_visible()
                    assert image.bounding_box()["width"] <= 390
                    assert download(page, "下载原件") == ("signature.dat", sample_png())
                    page.locator("#close-dialog").click()
                    if args.screenshots:
                        page.screenshot(path=str(args.screenshots / "mobile.png"), full_page=True)
                    with sqlite3.connect(data_dir / "app.db") as db:
                        count = db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
                    assert count == 6
                    raw_before = {path.name: path.read_bytes() for path in (data_dir / "raw").glob("*.dat")}
                    assert len(raw_before) == 6
                    stop_server(process)
                    process = start_server(port, data_dir, log)
                    page.reload()
                    authorize(page)
                    expect(page.locator("#results-body tr")).to_have_count(6)
                    assert raw_before == {path.name: path.read_bytes() for path in (data_dir / "raw").glob("*.dat")}
                    assert not errors, errors
                    browser.close()
                print(json.dumps({"frontend": "passed", "multi_file_upload": "passed", "drag_drop": "passed",
                                  "partial_errors": "passed", "classification": "passed", "details": "passed",
                                  "authenticated_downloads": "passed", "server_filters": "passed",
                                  "authenticated_original_previews": "passed",
                                  "schema_workspace": "passed", "taxonomy_workspace": "passed",
                                  "mapped_names": "passed", "analysis_retry": "passed",
                                  "network_errors": "passed", "mobile": "passed", "sqlite_rows": count,
                                  "raw_files": len(raw_before), "process_restart_persistence": "passed",
                                  "browser_errors": errors}))
            except BaseException:
                log.flush()
                log.seek(0)
                print(log.read(), file=sys.stderr)
                raise
            finally:
                stop_server(process)


if __name__ == "__main__":
    main()
