from concurrent.futures import ThreadPoolExecutor, TimeoutError
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fra_forecast.server import make_handler
from scripts.prepare_deployment import prepare


class HostingTests(unittest.TestCase):
    def test_concurrent_cold_start_requests_share_first_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            started, release, second_read = threading.Event(), threading.Event(), threading.Event()
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(folder, refresh_after_seconds=600))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()

            def refresh(root, **kwargs):
                started.set()
                if not release.wait(5):
                    raise RuntimeError("Test refresh was not released")
                (root / "forecast.json").write_text('{"forecast": [], "source": "test fixture"}')

            def request():
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    connection.request("GET", "/api/forecast")
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()

            exists = Path.exists
            def observed_exists(path):
                if started.is_set() and path.name == "forecast.json":
                    second_read.set()
                return exists(path)

            try:
                with patch("fra_forecast.server.refresh", side_effect=refresh) as fetch, patch.object(Path, "exists", observed_exists), ThreadPoolExecutor(2) as pool:
                    first = pool.submit(request)
                    try:
                        self.assertTrue(started.wait(2))
                        second = pool.submit(request)
                        self.assertTrue(second_read.wait(2))
                        with self.assertRaises(TimeoutError):
                            second.result(timeout=0.1)
                    finally:
                        release.set()
                    for result in (first.result(), second.result()):
                        self.assertEqual(result, (200, {"forecast": [], "source": "test fixture"}))
                    fetch.assert_called_once()
            finally:
                release.set()
                server.shutdown()
                server.server_close()
                worker.join()

    def test_git_deployment_starts_without_packaged_data_and_fetches_on_request(self):
        entry = (Path(__file__).resolve().parent.parent / "api" / "index.py").read_text()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            namespace = {"__file__": str(root / "api" / "index.py"), "__name__": "hosting_startup_test"}
            with patch("tempfile.mkdtemp", return_value=str(root / "cache")):
                exec(compile(entry, namespace["__file__"], "exec"), namespace)
            data = namespace["data_dir"]
            self.assertTrue(data.is_dir())
            server = ThreadingHTTPServer(("127.0.0.1", 0), namespace["handler"])
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            def refresh(root, **kwargs):
                (root / "forecast.json").write_text('{"forecast": [], "source": "test fixture"}')
            connection = HTTPConnection("127.0.0.1", server.server_port)
            try:
                with patch("fra_forecast.server.refresh", side_effect=refresh) as fetch:
                    connection.request("GET", "/api/index?_route=/api/forecast")
                    response = connection.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.loads(response.read())["source"], "test fixture")
                    fetch.assert_called_once_with(data, live_only=True, history_days=1)
            finally:
                connection.close()
                server.shutdown()
                server.server_close()
                worker.join()

    def test_outdated_snapshot_is_refreshed_before_answering(self):
        # A packaged bundle keeps its build-time mtime; serving it would show a past 48 h window,
        # and serverless hosts freeze background threads, so the refresh must finish first.
        with tempfile.TemporaryDirectory() as folder:
            snapshot = Path(folder) / "forecast.json"
            snapshot.write_text('{"source": "old bundle"}')
            os.utime(snapshot, (1, 1))
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(folder, refresh_after_seconds=600))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            def refresh(root, **kwargs):
                (root / "forecast.json").write_text('{"source": "fresh"}')
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                with patch("fra_forecast.server.refresh", side_effect=refresh) as fetch:
                    connection.request("GET", "/api/forecast")
                    response = connection.getresponse()
                    self.assertEqual((response.status, json.loads(response.read())), (200, {"source": "fresh"}))
                    fetch.assert_called_once()
            finally:
                connection.close()
                server.shutdown()
                server.server_close()
                worker.join()

    def test_missing_winter_file_is_built_before_answering(self):
        # A new serverless instance has no winter.json; it must not answer 404 until a full refresh.
        with tempfile.TemporaryDirectory() as folder:
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(folder, refresh_after_seconds=600))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            def build(root, client, **kwargs):
                (Path(root) / "winter.json").write_text('{"schema_version": "winter-0.1"}')
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                with patch("fra_forecast.winter.refresh_winter", side_effect=build) as fetch:
                    connection.request("GET", "/api/winter")
                    response = connection.getresponse()
                    self.assertEqual((response.status, json.loads(response.read())), (200, {"schema_version": "winter-0.1"}))
                    fetch.assert_called_once()
            finally:
                connection.close()
                server.shutdown()
                server.server_close()
                worker.join()

    def test_packaging_excludes_secrets_and_training_files(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "source", Path(folder) / "bundle"
            source.mkdir()
            (source / "forecast.json").write_text(json.dumps({"schema_version": "1.1", "forecast": [{}] * 48}))
            (source / ".env").write_text("SECRET=never-upload")
            (source / "training.csv").write_text("private")
            operations = source / "models" / "operations-v3"
            operations.mkdir(parents=True)
            (operations / "manifest.json").write_text('{}')
            history = source / "operations"
            history.mkdir()
            (history / "labels.csv").write_text("local source history")
            prepare(source, target)
            self.assertEqual(sorted(p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()),
                             ["forecast.json", "models/operations-v3/manifest.json"])
            with self.assertRaises(FileExistsError):
                prepare(source, target)

    def test_https_origin_and_stale_refresh(self):
        def wait_for(mock):
            deadline = time.monotonic() + 5
            while not mock.called and time.monotonic() < deadline:
                time.sleep(.01)

        with tempfile.TemporaryDirectory() as folder:
            snapshot = Path(folder) / "forecast.json"
            snapshot.write_text('{"forecast": []}')
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(folder, origin_scheme="https", refresh_after_seconds=600))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            def request(method, path, origin=None):
                connection = HTTPConnection("127.0.0.1", server.server_port)
                headers = {"Host": "fra.example", "X-FRA-Refresh": "1", "X-FRA-Chat": "1", "Content-Type": "application/json"}
                if origin:
                    headers["Origin"] = origin
                connection.request(method, path, body='{"message":"Wind?"}' if method == "POST" else None, headers=headers)
                response = connection.getresponse()
                result = response.status, json.loads(response.read())
                connection.close()
                return result
            try:
                with patch("fra_forecast.server.refresh", return_value={"refreshed": True}) as refresh:
                    self.assertEqual(request("GET", "/api/forecast")[0], 200)
                    refresh.assert_not_called()
                    twenty_minutes_ago = time.time() - 1200
                    os.utime(snapshot, (twenty_minutes_ago, twenty_minutes_ago))
                    started = time.monotonic()
                    self.assertEqual(request("GET", "/api/forecast")[0], 200)  # stale: served now, refreshed behind
                    wait_for(refresh)
                    refresh.assert_called_once_with(Path(folder), live_only=True, history_days=1)
                    self.assertLess(time.monotonic() - started, 5)
                    self.assertEqual(request("POST", "/api/refresh", "https://fra.example")[0], 200)
                    self.assertEqual(request("POST", "/api/refresh", "https://other.example")[0], 403)
                    self.assertEqual(request("POST", "/api/refresh", "http://fra.example")[0], 403)
                with patch("fra_forecast.server.chat.run", return_value=(200, {"answer": "ok"})):
                    self.assertEqual(request("POST", "/api/chat", "https://fra.example")[0], 200)
                with patch("fra_forecast.server.weather_bot.ask", return_value={"answer": "ok"}):
                    self.assertEqual(request("POST", "/api/weather-bot", "https://fra.example")[0], 200)
                with patch("fra_forecast.server.refresh", side_effect=OSError("offline")) as failing:
                    self.assertEqual(request("GET", "/api/forecast"), (200, {"forecast": []}))
                    wait_for(failing)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()
