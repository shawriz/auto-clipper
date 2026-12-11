"""
GPU er paharadar: Whisper ar LM Studio jeno KOKHONO ek shathe GPU te na thake (4 GB GPU -> crash).
Shob program (night, campaign, general, hits, ai_clip) ei lock nie tobei GPU kaj kore.
Ek program GPU use korle, onno ta opekkha kore (wait), crash kore na.
"""
import contextlib
import os
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "data" / "gpu.lock"
_local = threading.RLock()     # threads of one program take turns too
_depth = 0
_fh = None


def lms_unload():
    """LM Studio: take every loaded model off the GPU."""
    home = Path.home()
    for exe in ["lms", str(home / ".lmstudio" / "bin" / "lms.exe"),
                str(home / ".cache" / "lm-studio" / "bin" / "lms.exe")]:
        try:
            subprocess.run([exe, "unload", "--all"], capture_output=True, timeout=60)
            return True
        except Exception:
            continue
    return False


def lms_load(model, ctx=8192):
    """LM Studio: load the model with a big enough context (JIT load = only 2048 -> 'exceeds context size')."""
    home = Path.home()
    for exe in ["lms", str(home / ".lmstudio" / "bin" / "lms.exe"),
                str(home / ".cache" / "lm-studio" / "bin" / "lms.exe")]:
        try:
            subprocess.run([exe, "unload", "--all"], capture_output=True, timeout=60)
            r = subprocess.run([exe, "load", model, "--context-length", str(ctx), "--identifier", model, "-y"],
                               capture_output=True, text=True, timeout=300)
            print(f"[gpu] LM Studio load {model} ctx {ctx}: {'OK' if r.returncode == 0 else (r.stderr or r.stdout)[-150:]}", flush=True)
            return r.returncode == 0
        except Exception:
            continue
    return False


def _os_lock(fh):
    if os.name == "nt":
        import msvcrt
        while True:
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(3)
    else:
        import fcntl
        fcntl.flock(fh, fcntl.LOCK_EX)


def _os_unlock(fh):
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_UN)
    except OSError:
        pass


QDIR = ROOT / "data" / "gpu_queue"


def _wait_my_turn():
    """FIFO line: whoever asked for the GPU first (= finished downloading first) goes first.
    Each waiting program keeps a ticket file fresh; a ticket not refreshed for 60 s is a dead program."""
    import threading as _th
    QDIR.mkdir(exist_ok=True)
    me = QDIR / f"{time.time_ns()}_{os.getpid()}_{_th.get_ident()}"
    me.write_text("", encoding="utf-8")
    t0, said = time.time(), False
    try:
        while True:
            me.touch()
            live = []
            for t in QDIR.iterdir():
                try:
                    if time.time() - t.stat().st_mtime > 60:
                        t.unlink()                          # program died while waiting
                    else:
                        live.append(t)
                except OSError:
                    pass
            first = min(live, key=lambda t: int(t.name.split("_")[0])) if live else me
            if first == me:
                return me
            if not said and time.time() - t0 > 5:
                ahead = sum(1 for t in live if int(t.name.split("_")[0]) < int(me.name.split("_")[0]))
                print(f"[gpu] GPU line e {ahead} jon amar age - opekkha korchi ...", flush=True)
                said = True
            time.sleep(2)
    except Exception:
        return me


@contextlib.contextmanager
def turn(kind="whisper"):
    """with gpu.turn("whisper"): ...   /   with gpu.turn("ai"): ...
    whisper: first makes sure LM Studio has nothing on the GPU.
    ai     : afterwards takes the model off the GPU again."""
    global _depth, _fh
    _local.acquire()
    try:
        if _depth == 0:
            t0 = time.time()
            ticket = _wait_my_turn()                 # first come, first served
            _fh = open(LOCK, "a+")
            _os_lock(_fh)                            # the real lock (safety net)
            try:
                ticket.unlink()
            except OSError:
                pass
            if time.time() - t0 > 5:
                print(f"[gpu] onno program GPU chharlo, ekhon amar palla ({time.time() - t0:.0f}s wait)", flush=True)
        _depth += 1
        if kind == "whisper" and _depth == 1:
            lms_unload()
        yield
    finally:
        _depth -= 1
        if _depth == 0:
            if kind == "ai":
                lms_unload()
            _os_unlock(_fh)
            _fh.close()
            _fh = None
        _local.release()
