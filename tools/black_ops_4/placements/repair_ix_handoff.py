"""Repair the IX BO3 handoff without rerunning the expensive spline deformation.

The placement JSON is the authority.  MAP numbers follow the supplied Vantage
HTML converter's three-decimal rendering; HTML input JSON uses BO3AssetName.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys

REPO = Path(__file__).resolve().parents[3]
if not (REPO / "tools/cold_war/placements/bake_cw_splines.py").is_file():
    REPO = Path.cwd()          # (2026-12-06) run it from the repository folder
sys.path.insert(0, str(REPO / "tools/cold_war/placements"))
from bake_cw_splines import read_cast  # noqa: E402


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def decimal3(value):
    """Match JS Math.round(n*1000)/1000, avoiding scientific notation."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"Nonfinite placement number: {value!r}")
    rounded = math.floor(number * 1000 + 0.5) / 1000
    if rounded == 0:
        return "0"
    return f"{rounded:.3f}".rstrip("0").rstrip(".")


def model_lines(row):
    p, e, s = (row[key] for key in ("Position", "RotationDegrees", "ModelScale"))
    scale = [float(s[axis]) for axis in "XYZ"]
    if max(scale) - min(scale) >= 1e-6:
        raise ValueError(f"Nonuniform scale for {row['Name']}")
    name = row["Name"]
    if not re.fullmatch(r"[A-Za-z0-9_./%-]+", name):
        raise ValueError(f"Unsafe model name: {name!r}")
    origin = " ".join(decimal3(p[a]) for a in "XYZ")
    angles = " ".join(decimal3(e[a]) for a in "YZX")
    return ["{", '"classname" "misc_model"', f'"model" "{name}"',
            f'"origin" "{origin}"', f'"angles" "{angles}"',
            f'"modelscale" "{decimal3(scale[0])}"', "}"]


def write_map(path: Path, rows):
    lines = ["iwmap 4", "{", '"classname" "worldspawn"', "}"]
    for row in rows:
        lines.extend(model_lines(row))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    content = path.read_text(encoding="utf-8")
    if content.count('"classname" "misc_model"') != len(rows):
        raise AssertionError(f"MAP count mismatch: {path}")
    for line in content.splitlines():
        if line.startswith(('"origin" ', '"angles" ', '"modelscale" ')) and re.search(r"[eE][+-]?\d", line):
            raise AssertionError(f"Scientific notation in {path}: {line}")


def placement_outputs(root: Path):
    destination = root / "bo3_placements"
    html_inputs = root / "placements/html_inputs"
    summary = {}
    for category in ("static_models", "instanced_models", "dynamic_models"):
        source_rows = load(root / "placements" / f"{category}.json")
        rows = []
        for source in source_rows:
            if source.get("RequiresSplineDeformation"):
                raise ValueError(f"Unbaked spline in {category}")
            row = {"Name": source["BO3AssetName"], "Position": source["Position"],
                   "RotationDegrees": source["RotationDegrees"], "ModelScale": source["ModelScale"]}
            model_lines(row)  # validate before writing
            rows.append(row)
        save(html_inputs / f"ix_{category}.json", rows)
        write_map(destination / f"ix_{category}_REVIEW.map", rows)
        summary[category] = {"total": len(rows)}
    spline_rows = load(root / "splines/placements.json")
    for row in spline_rows:
        model_lines(row)
    save(html_inputs / "ix_splines.json", [{key: r[key] for key in
        ("Name", "Position", "RotationDegrees", "ModelScale")} for r in spline_rows])
    write_map(root / "splines/ix_splines_REVIEW.map", spline_rows)
    summary["splines"] = {"total": len(spline_rows)}
    save(root / "placements/decimal_map_report.json", summary)
    return summary


def package_splines(root: Path, *, limit: int | None = None, output_root: Path | None = None):
    """Give each baked CAST a standalone folder, with same-volume hardlinked assets."""
    report_path = root / "splines/bake_report.json"
    report = load(report_path)
    records = report["files"][:limit] if limit else report["files"]
    output_root = output_root or root
    source_model_root = (root / "models").resolve()
    packaged = []
    for index, record in enumerate(records, 1):
        name = record["Name"]
        if not re.fullmatch(r"ix_spline_\d{5}", name):
            raise ValueError(f"Unexpected spline name: {name}")
        old_cast = root / record["file"]
        source_folder = (root / record["source_model"]).parent.resolve()
        if not source_folder.is_relative_to(source_model_root):
            raise ValueError(f"Source outside model tree: {source_folder}")
        target_folder = output_root / "splines/models" / name
        target_cast = target_folder / f"{name}.cast"
        raw = old_cast.read_bytes()
        roots = read_cast(raw)
        references = 0
        for node in (node for cast_root in roots for node in cast_root.walk()):
            if node.ident != b"file" or "p" not in node.props:
                continue
            kind, count, value = node.props["p"]
            old_path = value.rstrip(b"\0").decode("utf-8").replace("\\", "/")
            dependency = (old_cast.parent / old_path).resolve()
            if not dependency.is_relative_to(source_folder) or not dependency.is_file():
                raise ValueError(f"Missing or external texture: {dependency}")
            local = dependency.relative_to(source_folder).as_posix()
            if not local.startswith("_images/"):
                raise ValueError(f"Unexpected texture path: {local}")
            node.props["p"] = (kind, count, local.encode("utf-8") + b"\0")
            references += 1
        if not references:
            raise ValueError(f"No texture references: {old_cast}")
        target_folder.mkdir(parents=True, exist_ok=True)
        for part in ("_images", "_mat_info"):
            source_part = source_folder / part
            if not source_part.is_dir():
                raise ValueError(f"Missing {part}: {source_folder}")
            for source in source_part.rglob("*"):
                if not source.is_file():
                    continue
                target = target_folder / part / source.relative_to(source_part)
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    try:
                        os.link(source, target)
                    except OSError:
                        shutil.copy2(source, target)
                if target.stat().st_size != source.stat().st_size:
                    raise AssertionError(f"Dependency size mismatch: {target}")
        new_raw = raw[:16] + b"".join(node.encode() for node in roots)
        target_cast.write_bytes(new_raw)
        check = read_cast(target_cast.read_bytes())
        files = [n for r in check for n in r.walk() if n.ident == b"file" and "p" in n.props]
        if len(files) != references:
            raise AssertionError(f"CAST texture reference mismatch: {target_cast}")
        for node in files:
            relative = node.props["p"][2].rstrip(b"\0").decode("utf-8")
            if not (target_folder / relative).is_file():
                raise AssertionError(f"CAST missing local texture: {target_folder / relative}")
        updated = dict(record)
        updated["previous_flat_file"] = record["file"]
        updated["previous_flat_sha256"] = record["sha256"]
        updated["file"] = target_cast.relative_to(output_root).as_posix()
        updated["sha256"] = hashlib.sha256(new_raw).hexdigest()
        packaged.append(updated)
        if index % 250 == 0:
            print(f"Packaged {index}/{len(records)}", flush=True)
    if output_root.resolve() == root.resolve() and limit is None:
        report["files"] = packaged
        report["packaging"] = {"layout": "per-model CAST, _mat_info, _images",
                               "source_dependencies": "hardlinked within XI_Port when supported",
                               "verified_models": len(packaged)}
        report["limitations"] = [x for x in report["limitations"] if "Textures reference ../../models" not in x]
        save(report_path, report)
        for record in packaged:
            (root / record["previous_flat_file"]).unlink()
    return {"packaged": len(packaged), "first": packaged[0]["file"] if packaged else None}


def verify_handoff(root: Path):
    counts = {}
    for category in ("static_models", "instanced_models", "dynamic_models", "splines"):
        source = (root / "splines/placements.json" if category == "splines"
                  else root / "placements" / f"{category}.json")
        html = root / "placements/html_inputs" / f"ix_{category}.json"
        map_path = (root / "splines/ix_splines_REVIEW.map" if category == "splines"
                    else root / "bo3_placements" / f"ix_{category}_REVIEW.map")
        source_rows, html_rows = load(source), load(html)
        if len(source_rows) != len(html_rows):
            raise AssertionError(f"HTML count mismatch: {category}")
        for original, prepared in zip(source_rows, html_rows):
            expected = original["Name"] if category == "splines" else original["BO3AssetName"]
            if prepared["Name"] != expected:
                raise AssertionError(f"HTML model mismatch: {category}")
            for key in ("Position", "RotationDegrees", "ModelScale"):
                if original[key] != prepared[key]:
                    raise AssertionError(f"HTML transform mismatch: {category}")
        content = map_path.read_text(encoding="utf-8")
        if content.count('"classname" "misc_model"') != len(source_rows):
            raise AssertionError(f"MAP count mismatch: {category}")
        for line in content.splitlines():
            if line.startswith(('"origin" ', '"angles" ', '"modelscale" ')) and re.search(r"[eE][+-]?\d", line):
                raise AssertionError(f"Scientific notation: {map_path}: {line}")
        counts[category] = len(source_rows)
    report = load(root / "splines/bake_report.json")
    if report["exported"] != len(report["files"]) or report["exported"] != counts["splines"]:
        raise AssertionError("Spline report count mismatch")
    if len(list((root / "splines/models").glob("*.cast"))):
        raise AssertionError("Obsolete flat spline CASTs remain")
    references = 0
    for record in report["files"]:
        path = root / record["file"]
        if path.parent.name != record["Name"] or path.stem != record["Name"]:
            raise AssertionError(f"Spline folder mismatch: {path}")
        for part in ("_images", "_mat_info"):
            if not (path.parent / part).is_dir():
                raise AssertionError(f"Missing {part}: {path.parent}")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != record["sha256"]:
            raise AssertionError(f"Spline SHA mismatch: {path}")
        files = [n for cast_root in read_cast(raw) for n in cast_root.walk()
                 if n.ident == b"file" and "p" in n.props]
        for node in files:
            relative = node.props["p"][2].rstrip(b"\0").decode("utf-8")
            if not relative.startswith("_images/") or not (path.parent / relative).is_file():
                raise AssertionError(f"Spline texture missing: {path}: {relative}")
        references += len(files)
    return {"map_and_html_counts": counts, "spline_casts_verified": len(report["files"]),
            "local_texture_references_verified": references}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--package", action="store_true")
    parser.add_argument("--placements", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output-root", type=Path)
    args = parser.parse_args()
    if not args.package and not args.placements and not args.verify:
        parser.error("Specify --package, --placements, and/or --verify")
    if args.package:
        print(json.dumps(package_splines(args.root, limit=args.limit, output_root=args.output_root), indent=2))
    if args.placements:
        print(json.dumps(placement_outputs(args.root), indent=2))
    if args.verify:
        print(json.dumps(verify_handoff(args.root), indent=2))


if __name__ == "__main__":
    main()
