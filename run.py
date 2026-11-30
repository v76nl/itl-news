import argparse
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"

print_lock = threading.Lock()


def log(prefix: str, message: str) -> None:
    with print_lock:
        print(f"[{prefix}] {message}", flush=True)


def stream_output(pipe, prefix: str) -> None:
    try:
        for line in iter(pipe.readline, ""):
            text = line.rstrip("\r\n")
            if text:
                log(prefix, text)
    finally:
        pipe.close()


def terminate_process_tree(proc: subprocess.Popen, name: str) -> None:
    if proc.poll() is not None:
        return

    log("launcher", f"{name} を停止しています...")
    try:
        if sys.platform.startswith("win"):
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def start_process(cmd: list[str], cwd: Path, prefix: str, extra_env: dict[str, str] | None = None) -> subprocess.Popen:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)

    kwargs: dict = {
        "cwd": str(cwd),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
        "env": env,
    }
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **kwargs)
    thread = threading.Thread(target=stream_output, args=(proc.stdout, prefix), daemon=True)
    thread.start()
    return proc


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="バックエンドとフロントエンドを同時に起動するランチャー")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="バックエンドを初期化実行 (src/reset_run.py) で起動する",
    )
    parser.add_argument(
        "--host",
        action="store_true",
        help="フロントエンドの Vite サーバーを --host 付きで公開する",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    uv_bin = shutil.which("uv")
    pnpm_bin = shutil.which("pnpm")
    if not uv_bin:
        log("launcher", "エラー: uv が見つかりません")
        return 1
    if not pnpm_bin:
        log("launcher", "エラー: pnpm が見つかりません")
        return 1

    backend_script = "src/reset_run.py" if args.reset else "src/main.py"
    backend_cmd = [uv_bin, "run", backend_script]
    frontend_cmd = [pnpm_bin, "dev"]
    if args.host:
        frontend_cmd.extend(["--", "--host"])

    log("launcher", f"バックエンドを起動: {' '.join(backend_cmd)}")
    log("launcher", f"フロントエンドを起動: {' '.join(frontend_cmd)}")

    backend_proc = start_process(
        backend_cmd,
        BACKEND_DIR,
        "backend",
        extra_env={"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
    )
    frontend_proc = start_process(frontend_cmd, FRONTEND_DIR, "frontend")

    backend_reported = False
    stop_requested = False

    def handle_signal(signum, _frame) -> None:
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_signal)

    try:
        while not stop_requested:
            backend_rc = backend_proc.poll()
            if backend_rc is not None and not backend_reported:
                backend_reported = True
                if backend_rc == 0:
                    log("backend", "収集・JSON出力が完了しました (フロントエンドは稼働を継続します)")
                else:
                    log("backend", f"処理が終了しました (終了コード: {backend_rc})")

            frontend_rc = frontend_proc.poll()
            if frontend_rc is not None:
                log("frontend", f"サーバーが終了しました (終了コード: {frontend_rc})")
                terminate_process_tree(backend_proc, "backend")
                return frontend_rc

            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        terminate_process_tree(backend_proc, "backend")
        terminate_process_tree(frontend_proc, "frontend")

    log("launcher", "すべてのプロセスを停止しました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
