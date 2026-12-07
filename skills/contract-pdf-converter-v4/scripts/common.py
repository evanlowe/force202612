from pathlib import Path
import hashlib, json


def resolve_paddle_device(requested="auto"):
    requested = str(requested or "auto").lower()
    if requested not in ("auto", "default"):
        return requested
    try:
        import paddle
        if paddle.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0:
            return "gpu:0"
    except (ImportError, RuntimeError, OSError, ValueError):
        pass
    return "cpu"


def resolve_ppstructure_profile(requested, device):
    requested = str(requested or "auto").lower()
    if requested != "auto":
        return requested
    return "server" if str(device).startswith("gpu") else "cpu-light"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def dump_json(data, path):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
