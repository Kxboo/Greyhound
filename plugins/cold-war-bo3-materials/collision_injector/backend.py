"""Native BO3 collision build coordinator. Verify never writes; only explicit actions build."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import csv
import ctypes
import hashlib
import io
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import time
import uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))          # an isolated Python (Greyhound's bundled one) does not add this folder: collision_core sits beside
import numpy as np
from collision_core import Bsp, inject, validate_collision, MODEL

APP_VERSION = "1.0.0"
SCHEMA = "bo3-collision-injector-run-v1"
# (plugin copy, 2026-11-26) nothing of any PC in here: the Black Ops III folder, the map and the package are always given by the caller
DEFAULT_ROOT = None
DEFAULT_WORKSPACE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "bo3_collision_injector" / "workspace"          # outside Black Ops III, per user
SILVER_PACKAGE = None
PROTECTED_PROCESSES = {"blackops3.exe", "cod2map64.exe", "cod2map.exe",
                       "linker_modtools.exe", "cod2rad64.exe", "cod2rad.exe"}
MAP_NAME = re.compile(r"^(?:zm|mp)_[A-Za-z0-9_]+$")
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|[{}]')
KV = re.compile(r'^\s*"([^"\r\n]+)"\s+"([^"\r\n]*)"', re.M)
ERROR_LINE = re.compile(r"^\s*(?:\^1|ERROR\b|FATAL\b)|FATAL ERROR|ASSERTBEGIN|Unhandled exception", re.I | re.M)


class SafetyError(RuntimeError):
    pass


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical(path):
    return os.path.normcase(str(Path(path).expanduser().resolve()))


def within(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def checked_path(path, root):
    path = Path(path).resolve()
    if not within(path, root):
        raise SafetyError(f"Path escapes the selected installation: {path}")
    return path


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def json_hash(value):
    return hash_bytes(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def signature(path):
    path = Path(path).resolve()
    before = path.stat()
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    after = path.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
        raise SafetyError(f"File changed during verification: {path}")
    return {"path": canonical(path), "sha256": digest, "size": after.st_size}


def read_stable(path):
    sig = signature(path)
    raw = Path(path).read_bytes()
    if hash_bytes(raw) != sig["sha256"]:
        raise SafetyError(f"File changed during reading: {path}")
    return raw, sig


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf8", newline="\n") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class Config:
    game_root: Path
    map_name: str
    package: Path
    offset: tuple[float, float, float]
    workspace: Path = DEFAULT_WORKSPACE
    receipt: Path | None = None

    def normalized(self):
        if not MAP_NAME.fullmatch(self.map_name):
            raise SafetyError("Choose a zm_... or mp_... map using letters, digits and underscores.")
        if len(self.offset) != 3 or not all(math.isfinite(float(v)) and abs(float(v)) < 1_000_000 for v in self.offset):
            raise SafetyError("XYZ values must be finite numbers with magnitude below 1,000,000.")
        root, work = Path(self.game_root).expanduser().resolve(), Path(self.workspace).expanduser().resolve()
        if work == Path(work.anchor) or within(work, root) or within(root, work):
            raise SafetyError("Choose a dedicated workspace outside the BO3 installation, such as the default folder on D.")
        package = Path(self.package).expanduser().resolve()
        if package.suffix.lower() != ".npz":
            raise SafetyError("Select a supported .npz collision package with its matching .json sidecar.")
        return Config(root, self.map_name, package, tuple(map(float, self.offset)), work,
                      Path(self.receipt).resolve() if self.receipt else None)

    def paths(self):
        root = self.game_root
        stem = root / "share/raw/maps" / self.map_name[:2] / self.map_name
        return {key: checked_path(value, root) for key, value in {
            "source": root / "map_source" / self.map_name[:2] / (self.map_name + ".map"),
            "bsp": stem.with_suffix(".d3dbsp"), "portal": stem.with_suffix(".d3dprt"),
            "lighting": stem.with_suffix(".led"),
            "ff": root / "usermaps" / self.map_name / "zone" / (self.map_name + ".ff"),
            "localized_ff": root / "usermaps" / self.map_name / "zone" / ("en_" + self.map_name + ".ff"),
            "zone": root / "usermaps" / self.map_name / "zone_source" / (self.map_name + ".zone"),
            "compiler": root / "bin/cod2map64.exe", "linker": root / "bin/linker_modtools.exe",
        }.items()}

    def profile(self):
        return {"game_root": canonical(self.game_root), "map_name": self.map_name,
                "package": canonical(self.package), "offset": list(self.offset)}

    def destination_key(self):
        return json_hash([canonical(self.game_root), self.map_name.lower()])[:24]


def discover_maps(game_root):
    root = Path(game_root).resolve()
    found = []
    for kind in ("zm", "mp"):
        folder = checked_path(root / "map_source" / kind, root)
        if folder.is_dir():
            found.extend(p.stem for p in folder.glob("*.map") if MAP_NAME.fullmatch(p.stem) and within(p, root))
    return sorted(set(found), key=str.casefold)


def prefab_refs(text):
    """Brace-aware entity-header parser adapted from the original Silver source audit."""
    nodes, stack, roots = [], [], []
    for token in TOKEN.finditer(text):
        word = token.group()
        if word == "{":
            index = len(nodes)
            nodes.append({"start": token.start(), "end": None, "children": []})
            if stack:
                nodes[stack[-1]]["children"].append(index)
            else:
                roots.append(index)
            stack.append(index)
        elif word == "}":
            if not stack:
                raise SafetyError("Unbalanced closing brace in map source.")
            nodes[stack.pop()]["end"] = token.end()
    if stack:
        raise SafetyError("Unbalanced opening brace in map source.")
    refs = []
    for index in roots:
        node = nodes[index]
        end = nodes[node["children"][0]]["start"] if node["children"] else node["end"] - 1
        model = dict(KV.findall(text[node["start"] + 1:end])).get("model", "")
        if model.lower().endswith(".map"):
            refs.append(model)
    return refs


def source_graph(game_root, source):
    root = (Path(game_root) / "map_source").resolve()
    files, active = {}, set()
    def visit(path):
        path = checked_path(path, root)
        key = canonical(path)
        if key in active:
            raise SafetyError(f"Prefab reference cycle: {path}")
        if key in files:
            return
        if len(files) >= 10000:
            raise SafetyError("Source graph exceeds the 10,000-map safety budget.")
        raw, sig = read_stable(path)
        active.add(key)
        files[key] = {"path": key, "relative": path.relative_to(root).as_posix(),
                      "sha256": sig["sha256"], "size": sig["size"]}
        for model in prefab_refs(raw.decode("latin1")):
            if PureWindowsPath(model).drive or Path(model).is_absolute():
                raise SafetyError(f"Absolute prefab reference is unsupported: {model}")
            visit(root / model.replace("\\", "/"))
        active.remove(key)
    visit(source)
    ordered = sorted(files.values(), key=lambda item: item["path"])
    return {"sha256": json_hash(ordered), "files": ordered}


def load_package(path):
    path = Path(path).resolve()
    raw, package_sig = read_stable(path)
    metadata, manifest_sig = read_stable(path.with_suffix(".json"))
    manifest = json.loads(metadata.decode("utf-8-sig"))
    if manifest.get("schema") not in {"bo4-world-collision-export-v1", "native-world-collision-export-v1"}:
        raise SafetyError("Unsupported package schema; arbitrary .ff/.map inputs are not supported.")
    if manifest.get("package_sha256") != package_sig["sha256"]:
        raise SafetyError("Package SHA-256 differs from its sidecar.")
    if not isinstance(manifest.get("source_map"), str) or not manifest["source_map"] or not manifest.get("materials"):
        raise SafetyError("Package lacks source-map or material identity.")
    with np.load(io.BytesIO(raw), allow_pickle=False) as archive:
        required = {"vertices", "triangles", "partitions", "aabb_bounds", "aabb_refs", "model_roots", "walkable"}
        if not required <= set(archive.files):
            raise SafetyError("Package is missing required arrays.")
        arrays = {name: archive[name] for name in required}
    v, tri, parts = arrays["vertices"], arrays["triangles"], arrays["partitions"]
    boxes, refs, roots = arrays["aabb_bounds"], arrays["aabb_refs"], arrays["model_roots"]
    if v.ndim != 2 or v.shape[1:] != (3,) or v.dtype.kind != "f" or not len(v) or not np.isfinite(v).all():
        raise SafetyError("Invalid source vertices.")
    for name, a, width in (("triangles", tri, 3), ("partitions", parts, 4), ("aabb_refs", refs, 3), ("model_roots", roots, 2)):
        if a.ndim != 2 or a.shape[1:] != (width,) or a.dtype.kind not in "ui" or not len(a) or a.min() < 0 or a.max() > 0xFFFFFFFF:
            raise SafetyError(f"Invalid {name} array.")
    if tri.max() >= len(v) or boxes.shape != (len(refs), 6) or not np.isfinite(boxes).all() or (boxes[:, 3:] < 0).any():
        raise SafetyError("Invalid source geometry or bounding boxes.")
    if roots[0, 1] <= 0 or any(int(first) + int(count) > len(refs) for first, count in roots):
        raise SafetyError("The package world/collision root ranges are invalid.")
    # Legacy BO4 packages include additional source-model root rows. The accepted
    # injector installs only roots[0] into the world; source inline models stay uninstalled.
    walk = arrays["walkable"]
    if walk.dtype != np.dtype("uint8") or walk.ndim != 1 or len(walk) != ((len(tri) * 3 + 31) // 32) * 4:
        raise SafetyError("Invalid edge-walkability array.")
    for material in manifest["materials"]:
        name = material.get("name", "").encode("utf8")
        if not name or len(name) >= 64 or b"\0" in name or any(
                not isinstance(material.get(k), int) or not 0 <= material[k] <= 0xFFFFFFFF for k in ("surface", "contents")):
            raise SafetyError("Invalid source material.")
    state = np.zeros(len(refs), dtype="u1")
    for root in range(len(refs)):
        if state[root] == 2:
            continue
        stack = [(root, False)]
        while stack:
            index, leaving = stack.pop()
            if leaving:
                state[index] = 2
                continue
            if state[index] == 1:
                raise SafetyError("Cycle in source collision tree.")
            if state[index] == 2:
                continue
            material, children, start = map(int, refs[index])
            if material >= len(manifest["materials"]) or children > 65535:
                raise SafetyError("Invalid source collision material or child reference.")
            state[index] = 1
            stack.append((index, True))
            if children:
                if start + children > len(refs):
                    raise SafetyError("Invalid source tree child range.")
                stack.extend((j, False) for j in range(start + children - 1, start - 1, -1))
            elif start >= len(parts):
                raise SafetyError("Source partition is out of range.")
    for count, start, unique, unused in parts:
        count, start, unique = int(count), int(start), int(unique)
        if not 0 < count <= 255 or start + count > len(tri) or len(np.unique(tri[start:start + count])) != unique:
            raise SafetyError("Invalid source partition or unique-vertex count.")
    return {"manifest": manifest, "arrays": arrays, "package": package_sig, "metadata": manifest_sig}


def has_translated_suffix(bsp, arrays):
    """Detect this package already appended at any translation, even a different selected XYZ."""
    actual_v = np.frombuffer(bsp.lumps.get(26, b""), dtype="<f4").reshape(-1, 3)
    actual_t = np.frombuffer(bsp.lumps.get(27, b""), dtype="<u4").reshape(-1, 3)
    v, tri = arrays["vertices"].astype("<f4"), arrays["triangles"]
    if len(actual_v) < len(v) or len(actual_t) < len(tri):
        return False
    if not np.array_equal(actual_t[-len(tri):], tri.astype("<u8") + len(actual_v) - len(v)):
        return False
    delta = actual_v[-len(v):].astype("float64") - v.astype("float64")
    spacing = max(float(np.abs(np.spacing(actual_v[-len(v):])).max()), float(np.abs(np.spacing(v)).max()), 1e-5)
    return bool(np.all(np.ptp(delta, axis=0) <= spacing * 4))


def inject_clean(raw, package, offset):
    clean = Bsp(raw)
    if has_translated_suffix(clean, package["arrays"]):
        raise SafetyError("The clean BSP already contains this package at an offset. A fresh clean compile is required.")
    original = dict(clean.lumps)
    report = inject(clean, package["arrays"], package["manifest"]["materials"], offset)
    output = clean.write()
    check = Bsp(output)
    if check.lumps != clean.lumps:
        raise SafetyError("BSP serialization round trip failed.")
    validate_collision(check)
    if clean.lumps[32][MODEL.size:] != original[32][MODEL.size:]:
        raise SafetyError("Existing inline models changed.")
    count = report["before"]["triangles"] * 3
    before_bits = np.unpackbits(np.frombuffer(original.get(28, b""), dtype="u1"), bitorder="little")[:count]
    after_bits = np.unpackbits(np.frombuffer(clean.lumps[28], dtype="u1"), bitorder="little")[:count]
    if not np.array_equal(before_bits, after_bits):
        raise SafetyError("Existing edge walkability changed.")
    report.update(existing_inline_models_preserved=True, existing_edge_walkability_preserved=True)
    return output, report


def build_inputs(config, progress=lambda text: None):
    config = config.normalized()
    paths = config.paths()
    progress("Validating source package and metadata...")
    package = load_package(config.package)
    for key in ("source", "zone", "compiler", "linker"):
        if not paths[key].is_file():
            raise SafetyError(f"Required {key} file was not found: {paths[key]}")
    zone_raw, zone_sig = read_stable(paths["zone"])
    expected = f"maps/{config.map_name[:2]}/{config.map_name}.d3dbsp".lower()
    bindings = {}
    for line in zone_raw.decode("utf-8-sig", errors="replace").splitlines():
        fields = [field.strip().strip('"') for field in line.split("//", 1)[0].strip().split(",")]
        if len(fields) >= 2 and fields[0] in {"col_map", "gfx_map"}:
            bindings.setdefault(fields[0], []).append(fields[1].replace("\\", "/").lower())
    if bindings.get("col_map") != [expected] or bindings.get("gfx_map") != [expected]:
        raise SafetyError("The .zone must directly bind exactly one col_map and gfx_map to this destination BSP.")
    progress("Fingerprinting the map and recursive prefab sources...")
    graph = source_graph(config.game_root, paths["source"])
    progress(f"Read {len(graph['files'])} source maps. Fingerprinting build tools and lighting...")
    identity = {"profile": config.profile(), "package": package["package"], "manifest": package["metadata"],
                "source_map": package["manifest"]["source_map"], "source_game": package["manifest"].get("source_game", "unspecified"),
                "source_graph": graph, "zone": zone_sig,
                "tools": {key: signature(paths[key]) for key in ("compiler", "linker")},
                "lighting": signature(paths["lighting"]) if paths["lighting"].is_file() else None}
    return config, paths, package, identity


def assert_inputs_current(config, identity):
    paths = config.paths()
    if signature(config.package) != identity["package"] or signature(config.package.with_suffix(".json")) != identity["manifest"]:
        raise SafetyError("Collision package or sidecar changed during the operation.")
    if source_graph(config.game_root, paths["source"]) != identity["source_graph"]:
        raise SafetyError("A map/prefab source changed. Save edits, then rebuild.")
    if signature(paths["zone"]) != identity["zone"]:
        raise SafetyError("The zone source changed during the operation.")
    if any(signature(paths[key]) != value for key, value in identity["tools"].items()):
        raise SafetyError("A build tool changed during the operation.")
    lighting = signature(paths["lighting"]) if paths["lighting"].is_file() else None
    if lighting != identity["lighting"]:
        raise SafetyError("Lighting changed during the operation.")


def select_receipt(config):
    if config.receipt:
        return config.receipt
    pointer = config.workspace / "latest" / (config.destination_key() + ".json")
    if pointer.is_file():
        selected = Path(read_json(pointer)["receipt"]).resolve()
        if not within(selected, config.workspace / "runs"):
            raise SafetyError("Workspace receipt pointer escapes its runs directory.")
        return selected
    legacy = config.package.parent / "build" / (config.map_name + "-native-build.json")
    return legacy if legacy.is_file() else None


def verify_receipt(config, paths, package, identity, receipt_path, progress):
    receipt_path = Path(receipt_path)
    receipt_raw, receipt_sig = read_stable(receipt_path)
    receipt = json.loads(receipt_raw.decode("utf-8-sig"))
    native = receipt.get("schema") == SCHEMA
    if native:
        if receipt.get("status") != "succeeded" or not receipt.get("injection_verified"):
            raise SafetyError("Selected/latest run is not a successful verified injection. Inspect its log or rebuild.")
        if receipt.get("identity") != identity:
            raise SafetyError("Selection, package, metadata, sources, tools or lighting differ from this receipt.")
        bsp_sig = receipt.get("bsp")
        base = receipt.get("clean_bsp", {})
        if not isinstance(bsp_sig, dict) or bsp_sig.get("path") != canonical(paths["bsp"]):
            raise SafetyError("Receipt names a different destination BSP.")
        clean_path = Path(base.get("path", ""))
        if not clean_path.is_file() or signature(clean_path) != base:
            raise SafetyError("Receipt's clean BSP is missing or changed.")
        expected_hash = bsp_sig["sha256"]
        linked = receipt.get("linked_verified", False)
        recorded_ff = receipt.get("ff") or {}
    else:
        required = {"installed_bsp", "installed_bsp_sha256", "collision_sha256", "offset",
                    "source", "source_sha256", "source_map", "destination_map", "before", "after"}
        if not required <= receipt.keys():
            raise SafetyError("This is not a supported legacy native-build receipt.")
        if (canonical(receipt["installed_bsp"]) != canonical(paths["bsp"]) or
                canonical(receipt["source"]) != canonical(paths["source"]) or
                receipt["destination_map"] != config.map_name or
                receipt["source_map"] != package["manifest"]["source_map"] or
                receipt["collision_sha256"] != package["package"]["sha256"] or
                receipt["offset"] != list(config.offset) or
                receipt["source_sha256"] != signature(paths["source"])["sha256"]):
            raise SafetyError("Legacy receipt does not match the destination, package, source or offset.")
        inventory_path = receipt_path.parent / "nested-collision-inventory-after.json"
        if not inventory_path.is_file():
            raise SafetyError("Legacy receipt lacks a historical recursive source audit. Rebuild for safe adoption.")
        inventory = read_json(inventory_path)
        historical = {canonical(path): info["sha256"] for path, info in inventory.items()}
        current = {item["path"]: item["sha256"] for item in identity["source_graph"]["files"]}
        if historical != current:
            raise SafetyError("Map/prefab sources differ from the legacy build's historical audit.")
        clean_path = receipt_path.parent / (config.map_name + "-last-clean.d3dbsp")
        if not clean_path.is_file():
            raise SafetyError("Legacy clean BSP is missing. Rebuild is required.")
        base = signature(clean_path)
        expected_hash = receipt["installed_bsp_sha256"]
        linked = receipt.get("linked", False)
        recorded_ff = {"path": canonical(receipt["ff"]), "sha256": receipt.get("ff_sha256")} if receipt.get("ff") else {}
    current_bsp = signature(paths["bsp"])
    if current_bsp["sha256"] != expected_hash:
        raise SafetyError("Current BSP differs from its injection receipt. Compile may have replaced it.")
    progress("Reconstructing the injection in memory from its clean base...")
    clean_raw, clean_sig = read_stable(clean_path)
    if clean_sig != base:
        raise SafetyError("Clean BSP changed during verification.")
    reconstructed, collision = inject_clean(clean_raw, package, config.offset)
    if hash_bytes(reconstructed) != current_bsp["sha256"]:
        raise SafetyError("Clean BSP + package + offset do not exactly reconstruct the current BSP.")
    if not native and (collision["before"] != receipt["before"] or collision["after"] != receipt["after"]):
        raise SafetyError("Legacy collision counts differ from the reconstructed geometry.")
    current_ff = signature(paths["ff"]) if paths["ff"].is_file() else None
    linked_current = bool(linked and current_ff and recorded_ff.get("path") == current_ff["path"]
                          and recorded_ff.get("sha256") == current_ff["sha256"])
    assert_inputs_current(config, identity)
    if signature(paths["bsp"]) != current_bsp or signature(receipt_path) != receipt_sig:
        raise SafetyError("BSP or receipt changed during verification.")
    return {"kind": "native" if native else "legacy", "receipt": canonical(receipt_path),
            "receipt_sha256": receipt_sig["sha256"], "bsp": current_bsp, "clean_bsp": base,
            "collision": collision, "ff": current_ff, "linked_ff_current": linked_current}


def verify(config, progress=lambda text: None):
    """Read-only: no folder, profile, receipt, lock or output writes."""
    config, paths, package, identity = build_inputs(config, progress)
    result = {"source_valid": True, "injection_current": False, "linked_ff_current": False,
              "gameplay_tested": False, "can_relink": False, "can_adopt": False,
              "identity": identity, "source_triangles": len(package["arrays"]["triangles"]),
              "source_files": len(identity["source_graph"]["files"]),
              "source_game": identity["source_game"], "source_map": identity["source_map"],
              "destination_map": config.map_name, "offset": list(config.offset),
              "lighting": "Existing lighting reused; Light is not run.",
              "limitations": {"source_inline_models": False, "global_rotation_scale": False,
                              "static_model_ray_collision": False,
                              "compact_shapes_included": package["manifest"].get("compact_shapes_included")}}
    receipt_path = select_receipt(config)
    if not receipt_path:
        result["message"] = "Source valid. No injection receipt found; use Rebuild with collision."
        return result
    result["selected_receipt"] = canonical(receipt_path)
    try:
        proof = verify_receipt(config, paths, package, identity, receipt_path, progress)
        result.update(injection_current=True, linked_ff_current=proof["linked_ff_current"], can_relink=True,
                      can_adopt=proof["kind"] == "legacy", proof=proof)
        result["message"] = ("Injection current; fastfile matches its receipt." if proof["linked_ff_current"] else
                             "Injection current. Fastfile differs from this receipt or has not been verified here.")
    except (OSError, ValueError, KeyError, TypeError, SafetyError) as error:
        result["message"] = str(error)
    return result


def process_list():
    if os.name != "nt":
        raise SafetyError("Build actions require Windows process guards.")
    # Windows says where it is installed (SystemRoot, or windir); no folder is assumed here.
    executable = Path(os.environ.get("SystemRoot") or os.environ.get("windir") or "") / "System32/tasklist.exe"
    result = subprocess.run([str(executable), "/FO", "CSV", "/NH"], capture_output=True,
                            text=True, errors="replace", timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode != 0:
        raise SafetyError("Could not inspect running processes; build actions are blocked.")
    rows = []
    for row in csv.reader(io.StringIO(result.stdout)):
        if len(row) >= 2:
            try:
                rows.append({"name": row[0].lower(), "pid": int(row[1])})
            except ValueError:
                pass
    if not rows:
        raise SafetyError("Windows returned no readable process list.")
    return rows


def guard_processes(provider=process_list):
    blocked = [row for row in provider() if row["name"].lower() in PROTECTED_PROCESSES]
    if blocked:
        raise SafetyError("Finish the running game/build first: " +
                          ", ".join(f'{row["name"]} (PID {row["pid"]})' for row in blocked))


@contextmanager
def build_lock(config):
    """Windows mutex covers a BO3 installation even across different chosen workspaces."""
    mutex, kernel, stream, locked = None, None, None, False
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel.CreateMutexW.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        ctypes.set_last_error(0)
        mutex = kernel.CreateMutexW(None, False, "Local\\BO3CollisionInjector_" + json_hash(canonical(config.game_root))[:32])
        existed = ctypes.get_last_error() == 183
        if not mutex:
            raise SafetyError("Could not acquire the Windows build mutex.")
        if existed:
            kernel.CloseHandle(mutex)
            raise SafetyError("Another injector operation owns this BO3 installation.")
    try:
        config.workspace.mkdir(parents=True, exist_ok=True)
        stream = (config.workspace / "build.lock").open("a+b")
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        locked = True
        yield
    except OSError as error:
        if not locked:
            raise SafetyError("Cannot lock the workspace; another operation may own it.") from error
        raise
    finally:
        if stream:
            if locked:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            stream.close()
        if mutex:
            kernel.CloseHandle(mutex)


# (2026-11-28, user) "force ignore errors on for the injection": like the Launcher's "Ignore Errors" box. ON by default for the LINK stage only: a
# link that finished (its "done:" line and exit 0) with red error lines (bad materials, empty effects, a missing colour grade) is accepted and every
# error line is said, counted and kept in the receipt. A compile error, an assertion, a crash or a link that did not finish still stops everything.
# --strict turns it off.
IGNORE_LINK_ERRORS = True
HARD_FAIL = re.compile(r"FATAL ERROR|ASSERTBEGIN|Unhandled exception|UNRECOVERABLE ERROR", re.I)


def all_zones_done(text):
    """every zone the linker started ("Linking \"<zone>\"") ended with its "done:" line (the map AND its localized zone)"""
    started = len(re.findall(r'Linking "[^"]+"', text))
    return started > 0 and len(re.findall(r"\bdone:\s*\d+m[\d.]+s", text)) >= started


def classify_exit(code, text, stage, map_name):
    ignored = []
    if ERROR_LINE.search(text):
        # (2026-11-28, zm_game_show) the linker exits with an error code whenever it printed error lines, even when it finished the map (the Launcher's
        # "Ignore Errors" hides exactly that): finished = its "done:" line, whatever the code.
        finished = re.search(r"\bdone:\s*\d+m[\d.]+s", text)
        if not (IGNORE_LINK_ERRORS and stage == "link" and finished and not HARD_FAIL.search(text)):
            raise SafetyError(f"{stage} reported an error/assertion; inspect its log." + (
                "" if stage != "link" else " (Errors are only ignored when the link finished without a fatal or unrecoverable error.)"))
        ignored = [line.strip() for line in text.splitlines() if ERROR_LINE.search(line) and line.strip()]
        print("!! IGNORED %d error lines of the link (like the Launcher's 'Ignore Errors'); the map is built. First ones:" % len(ignored), file=sys.stderr, flush=True)
        for line in ignored[:12]:
            print("   " + line[:200], file=sys.stderr, flush=True)
    # (2026-12-07, mp_icbm) every yellow (^3) line of the tools is a warning, not only "^3Found": '^3Cookie ... ignored for light' was missed
    warnings = [line.strip() for line in text.splitlines()
                if "WARNING:" in line.upper() or re.match(r"\s*\^3\S", line)] + ["IGNORED ERROR: " + x for x in ignored]
    if code == 0:
        return {"exit_code": 0, "outcome": "passed_with_warnings" if warnings else "passed", "warnings": warnings}
    if ignored:          # a finished link whose error lines were ignored (checked above): its error exit code is the same thing
        print("!! the link exited with code %s because of the %d ignored error lines; the map is built" % (code, len(ignored)), file=sys.stderr, flush=True)
        return {"exit_code": code, "outcome": "passed_with_ignored_errors", "warnings": warnings}
    bad_nodes = re.search(r"\^3Found ([1-9]\d*) bad nodes, \d+ useless nodes, dumped to .*[\\/]" +
                          re.escape(map_name) + r"\.badnodes file\.", text)
    expected_map = f"game_map:maps/{map_name[:2]}/{map_name}.d3dbsp"
    if (code == 1000 and stage == "link" and bad_nodes and expected_map in text.replace("\\", "/")
            and re.search(r"\bdone:\s*\d+m[\d.]+s", text)):
        return {"exit_code": 1000, "outcome": "passed_with_known_navigation_warning", "warnings": warnings}
    # (2026-11-28, zm_gluboko) the linker also returns 1000 when it FINISHED with warnings only ("^3Found 3 bad bulletmeshes"): 0 error lines,
    # its "done:" lines, no fatal / unrecoverable error. That is a built map, accepted and its warnings listed.
    if (code == 1000 and stage == "link" and re.search(r"\bdone:\s*\d+m[\d.]+s", text) and not HARD_FAIL.search(text)
            and (ignored or not ERROR_LINE.search(text))):
        print("!! the link finished with warnings (exit code 1000): %s" % ("; ".join(w[:120] for w in warnings[:4]) or "none listed"), file=sys.stderr, flush=True)
        return {"exit_code": 1000, "outcome": "passed_with_warnings", "warnings": warnings}
    # (2026-12-07, mp_icbm: "link returned unrecognized exit code 2000" on a link that FINISHED both zones) the linker's exit code counts its
    # warning kinds in thousands: 1000 for one ("^3Found 3 bad bulletmeshes", zm_gluboko), 2000 for two (mp_icbm: an ignored effect cookie and
    # 7 bad bulletmeshes). A finished link (its "done:" line), no error line, no fatal / unrecoverable error: a built map, warnings listed.
    if (stage == "link" and code > 0 and code % 1000 == 0 and all_zones_done(text) and not HARD_FAIL.search(text)
            and not ERROR_LINE.search(text)):
        print("!! the link finished with warnings (exit code %d): %s" % (code, "; ".join(w[:120] for w in warnings[:4]) or "none listed"), file=sys.stderr, flush=True)
        return {"exit_code": code, "outcome": "passed_with_warnings", "warnings": warnings}
    raise SafetyError(f"{stage} returned unrecognized exit code {code}.")


def run_tool(args, game_root, log_path, stage, map_name, expected, progress):
    before = {str(p): (p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None for p in expected}
    env = os.environ.copy()
    env.update(TA_GAME_PATH=str(game_root) + os.sep, TA_TOOLS_PATH=str(game_root) + os.sep,
               TA_LOCAL_ASSET_CACHE=str(game_root / "share/assetconvert") + os.sep)
    started, clock = time.time(), time.monotonic()
    with Path(log_path).open("xb") as output:
        process = subprocess.Popen([str(arg) for arg in args], cwd=game_root, env=env,
                                   stdout=output, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        progress(f"{stage.title()} running (PID {process.pid}). Log: {log_path}")
        try:
            last_progress = 0
            while process.poll() is None:
                time.sleep(0.5)
                if time.monotonic() - clock > 1800:
                    raise SafetyError(f"{stage} exceeded 30 minutes.")
                if "ASSERTBEGIN" in Path(log_path).read_text(errors="replace"):
                    raise SafetyError(f"{stage} asserted.")
                if time.monotonic() - last_progress >= 5:
                    progress(f"{stage.title()} running — {int(time.monotonic() - clock)} seconds")
                    last_progress = time.monotonic()
        except BaseException:
            # Stop only the process started by this operation, never games/editors.
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            raise
    text = Path(log_path).read_text(errors="replace")
    outcome = classify_exit(process.returncode, text, stage, map_name)
    for path in expected:
        if not path.is_file():
            raise SafetyError(f"{stage} did not create {path.name}.")
        stat = path.stat()
        if stat.st_mtime < started - 2 or before[str(path)] == (stat.st_mtime_ns, stat.st_size):
            raise SafetyError(f"{stage} did not produce a fresh {path.name}.")
    marker = r"main:\s*[\d.]+\s+secs" if stage == "compile" else r"\bdone:\s*\d+m[\d.]+s"
    if not re.search(marker, text):
        raise SafetyError(f"{stage} completion marker was not found.")
    outcome.update(log=canonical(log_path), elapsed_seconds=round(time.monotonic() - clock, 2),
                   command=[str(arg) for arg in args])
    return outcome


def copy_immutable(source, destination):
    source, destination = Path(source), Path(destination)
    expected = signature(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, destination.open("xb") as dst:
        shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
        dst.flush()
        os.fsync(dst.fileno())
    actual = signature(destination)
    if actual["sha256"] != expected["sha256"] or signature(source) != expected:
        raise SafetyError(f"Backup verification failed: {source}")
    return actual


class Engine:
    def __init__(self, progress=lambda text: None, processes=process_list, runner=run_tool):
        self.progress, self.processes, self.runner = progress, processes, runner

    def operate(self, requested, action):
        if action not in {"rebuild", "relink", "adopt"}:
            raise SafetyError("Unsupported action.")
        config = requested.normalized()
        previous_receipt = select_receipt(config) if action != "rebuild" else None
        with build_lock(config):
            run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:10]
            folder = config.workspace / "runs" / run_id
            folder.mkdir(parents=True, exist_ok=False)
            receipt_path = folder / "receipt.json"
            receipt = {"schema": SCHEMA, "version": APP_VERSION, "run_id": run_id,
                       "action": action, "started_utc": utc(), "status": "running",
                       "stage": "preflight", "injection_verified": False, "linked_verified": False,
                       "gameplay_tested": False, "stages": [], "backups": {},
                       "implementation": {name: signature(Path(__file__).parent / name)
                                          for name in ("backend.py", "collision_core.py")}}
            def save():
                atomic_json(receipt_path, receipt)
                atomic_json(config.workspace / "latest" / (config.destination_key() + ".json"),
                            {"receipt": canonical(receipt_path), "run_id": run_id, "status": receipt["status"]})
            save()
            try:
                if action != "adopt":
                    guard_processes(self.processes)
                config, paths, package, identity = build_inputs(config, self.progress)
                receipt["identity"] = identity
                save()
                if action in {"relink", "adopt"}:
                    if not previous_receipt:
                        raise SafetyError("No injection receipt is available. Verify or rebuild first.")
                    proof = verify_receipt(config, paths, package, identity, previous_receipt, self.progress)
                    if action == "adopt" and proof["kind"] != "legacy":
                        raise SafetyError("Selected receipt is already native; adoption is unnecessary.")
                    receipt["provenance"] = {"receipt": proof["receipt"], "sha256": proof["receipt_sha256"],
                                             "kind": proof["kind"], "historical_tool_signatures_available": proof["kind"] == "native"}
                    receipt["stage"] = "copy_verified_clean_base"
                    receipt["clean_bsp"] = copy_immutable(proof["clean_bsp"]["path"], folder / "clean.d3dbsp")
                    receipt.update(bsp=proof["bsp"], collision=proof["collision"], injection_verified=True)
                    if action == "adopt":
                        assert_inputs_current(config, identity)
                        if signature(paths["bsp"]) != receipt["bsp"]:
                            raise SafetyError("BSP changed during adoption.")
                        receipt.update(linked_verified=proof["linked_ff_current"], ff=proof["ff"],
                                       status="succeeded", stage="complete", finished_utc=utc())
                        save()
                        self.progress("Saved verified legacy lineage on D. No game files changed.")
                        return receipt_path, receipt
                else:
                    receipt["stage"] = "backup"
                    self.progress("Saving verified backups to the workspace...")
                    for key in ("bsp", "portal", "ff", "localized_ff"):
                        if paths[key].is_file():
                            receipt["backups"][key] = copy_immutable(paths[key], folder / "before" / paths[key].name)
                    save()
                    assert_inputs_current(config, identity)
                    guard_processes(self.processes)
                    # Removing only the backed-up BSP means a stale compiler output cannot pass as fresh.
                    if paths["bsp"].exists():
                        backup = receipt["backups"].get("bsp")
                        if not backup or signature(paths["bsp"])["sha256"] != backup["sha256"]:
                            raise SafetyError("BSP changed after backup; compile was blocked.")
                        paths["bsp"].unlink()
                    receipt["stage"] = "compile"
                    save()
                    outcome = self.runner([paths["compiler"], "-platform", "pc", "-loadFrom", paths["source"], paths["bsp"]],
                                          config.game_root, folder / "compile.log", "compile", config.map_name,
                                          [paths["bsp"]], self.progress)
                    receipt["stages"].append(outcome)
                    assert_inputs_current(config, identity)
                    receipt["stage"] = "inject"
                    receipt["clean_bsp"] = copy_immutable(paths["bsp"], folder / "clean.d3dbsp")
                    save()
                    self.progress("Injecting once into the fresh clean BSP...")
                    raw, base_sig = read_stable(paths["bsp"])
                    if base_sig["sha256"] != receipt["clean_bsp"]["sha256"]:
                        raise SafetyError("Compiler BSP changed before injection.")
                    injected, collision = inject_clean(raw, package, config.offset)
                    guard_processes(self.processes)
                    assert_inputs_current(config, identity)
                    if signature(paths["bsp"]) != base_sig:
                        raise SafetyError("BSP changed before installation.")
                    temporary = paths["bsp"].with_name(paths["bsp"].name + "." + run_id + ".tmp")
                    try:
                        with temporary.open("xb") as stream:
                            stream.write(injected)
                            stream.flush()
                            os.fsync(stream.fileno())
                        os.replace(temporary, paths["bsp"])
                    finally:
                        temporary.unlink(missing_ok=True)
                    receipt["bsp"] = signature(paths["bsp"])
                    if receipt["bsp"]["sha256"] != hash_bytes(injected):
                        raise SafetyError("Installed BSP differs from the validated injection.")
                    receipt.update(collision=collision, injection_verified=True)
                    save()
                receipt["stage"] = "link"
                # Relink cannot enter the injection branch above.
                if action == "relink":
                    for key in ("ff", "localized_ff"):
                        if paths[key].is_file():
                            receipt["backups"][key] = copy_immutable(paths[key], folder / "before" / paths[key].name)
                guard_processes(self.processes)
                assert_inputs_current(config, identity)
                if signature(paths["bsp"]) != receipt["bsp"]:
                    raise SafetyError("BSP changed before Link.")
                save()
                outcome = self.runner([paths["linker"], "-language", "english", "-modsource", config.map_name],
                                      config.game_root, folder / "link.log", "link", config.map_name,
                                      [paths["ff"]], self.progress)
                receipt["stages"].append(outcome)
                receipt["stage"] = "verify_outputs"
                if signature(paths["bsp"]) != receipt["bsp"]:
                    raise SafetyError("BSP changed during Link.")
                assert_inputs_current(config, identity)
                receipt.update(ff=signature(paths["ff"]), linked_verified=True, status="succeeded",
                               stage="complete", finished_utc=utc())
                save()
                self.progress("Build verified. Gameplay has not been tested by this utility.")
                return receipt_path, receipt
            except BaseException as error:
                receipt.update(status="failed", failed_stage=receipt["stage"], error=str(error),
                               injection_verified=False, linked_verified=False, gameplay_tested=False,
                               finished_utc=utc())
                save()
                self.progress(f"Operation failed. Receipt: {receipt_path}")
                # 2026-11-28: a stop after the inject or the link said "nothing was changed" while the compiled map already held the new
                # collision and the game files were linked (zm_gluboko, the map was saved in Radiant during the link). Say what is in place.
                stage = receipt.get("failed_stage")
                if stage == "verify_outputs":
                    done = ("ALREADY CHANGED: the compiled map holds the injected collision and the game files were linked, but a check "
                            "after the link did not pass. Fix the reason, then run the injection again.")
                elif stage == "link":
                    done = ("ALREADY CHANGED: the compiled map holds the injected collision; the game files may be part linked. "
                            "Run the injection again.")
                else:
                    done = "Nothing in the game was changed."
                raise SafetyError(f"{error}\n{done}\nFailure receipt: {receipt_path}") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "rebuild", "relink", "adopt"))
    parser.add_argument("--game-root", type=Path, required=True)
    parser.add_argument("--map", dest="map_name", required=True)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--offset", type=float, nargs=3, default=(0, 0, 0))
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--strict", action="store_true", help="stop on any error line of the link too (default: link errors are ignored and listed, like the Launcher's 'Ignore Errors')")
    args = parser.parse_args()
    global IGNORE_LINK_ERRORS
    IGNORE_LINK_ERRORS = not args.strict
    cfg = Config(args.game_root, args.map_name, args.package, tuple(args.offset), args.workspace, args.receipt)
    progress = lambda line: print(line, file=sys.stderr, flush=True)
    if args.action == "verify":
        print(json.dumps(verify(cfg, progress), indent=2))
    else:
        path, receipt = Engine(progress).operate(cfg, args.action)
        print(json.dumps({"receipt": str(path), "status": receipt["status"]}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except SafetyError as stop:          # a check that did not pass: one plain line, not a traceback
        print("STOPPED: %s" % stop)          # the error says what, if anything, was already changed
        raise SystemExit(2)
