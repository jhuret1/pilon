"""Transport frozen holdout material separately from the prediction checkout.

The custodian alone keeps the AES key. Export only the three visible files for
each domain to a clean prediction workspace. Return predictions to the
custodian for scoring; the predictor never needs the key or the oracle.
"""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile

from .authoring import load
from .corpus import DOMAINS
from .manifest import FILES, MANIFEST, ROOT, VISIBLE, digest


SEALED = ROOT / "benchmarks/holdout-v3.aes.json"


def _exclusive(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as out:
        out.write(content)


def _material(archive, keyfile):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    data = load(archive)
    if data["manifest_sha256"] != digest(MANIFEST):
        raise ValueError("Wrong corpus manifest")
    key = base64.b64decode(keyfile.read_bytes(), validate=True)
    plain = AESGCM(key).decrypt(base64.b64decode(data["nonce"]), base64.b64decode(data["ciphertext"]),
                                data["manifest_sha256"].encode("ascii"))
    return zipfile.ZipFile(io.BytesIO(plain))


def seal(files, archive, keyfile):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if archive.exists() or keyfile.exists():
        raise ValueError("Choose new destinations to avoid overwriting a holdout or key")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for name, path in sorted(files.items()):
            z.writestr(name, path.read_bytes())
    key, nonce, manifest_hash = AESGCM.generate_key(256), os.urandom(12), digest(MANIFEST)
    encrypted = AESGCM(key).encrypt(nonce, stream.getvalue(), manifest_hash.encode("ascii"))
    data = dict(format="AES-256-GCM/ZIP", manifest_sha256=manifest_hash,
                nonce=base64.b64encode(nonce).decode(), ciphertext=base64.b64encode(encrypted).decode())
    _exclusive(keyfile, base64.b64encode(key))
    _exclusive(archive, (json.dumps(data, separators=(",", ":")) + "\n").encode())
    with _material(archive, keyfile) as z:
        assert set(z.namelist()) == set(files)
        if any(z.read(name) != path.read_bytes() for name, path in files.items()):
            raise RuntimeError("Round-trip custody check failed")


def _test_file(z, manifest, domain, name):
    data = z.read(f"test/{domain}/{name}")
    expected = manifest["domains"][domain]["test"]["hashes"][name]
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Frozen file mismatch: {domain}/{name}")
    return data


def export_inputs(archive, keyfile, out):
    if out.exists():
        raise ValueError("Use a new empty destination")
    manifest = load(MANIFEST)
    with _material(archive, keyfile) as z:
        for d in DOMAINS:
            for name in VISIBLE:
                _exclusive(out / d / name, _test_file(z, manifest, d, name))


def restore_private(archive, keyfile, out):
    """Reconstruct study authoring, review and scoring files on a custodian machine."""
    if out.exists():
        raise ValueError("Restore to a new directory")
    root = out.resolve()
    with _material(archive, keyfile) as z:
        for name in z.namelist():
            path = (root / name).resolve()
            if not path.is_relative_to(root) or path == root:
                raise ValueError("Unsafe member path")
            _exclusive(path, z.read(name))


def score_predictions(archive, keyfile, predictions_manifest, out):
    from .scoring import score
    snapshot = load(predictions_manifest)
    if snapshot["corpus_sha256"] != digest(MANIFEST):
        raise ValueError("Prediction lock belongs to a different corpus")
    manifest = load(MANIFEST)
    selection = snapshot.get("selection", {})
    if selection.get("split") != "test":
        raise ValueError("A held-out score requires a test-split prediction lock")
    fingerprints = {d: {name: manifest["domains"][d]["test"]["hashes"][name] for name in VISIBLE}
                    for d in DOMAINS}
    if selection.get("visible_sha256") != fingerprints or snapshot.get("selection_sha256") is None:
        raise ValueError("Prediction lock does not identify the frozen visible test inputs")
    results = {}
    with _material(archive, keyfile) as z:
        for d in DOMAINS:
            data = {n: _test_file(z, manifest, d, n) for n in FILES}
            req = [json.loads(s) for s in data["requests.jsonl"].splitlines()]
            prods = [json.loads(s) for s in data["products.jsonl"].splitlines()]
            file = predictions_manifest.parent / (d + ".json")
            if digest(file) != snapshot["predictions_sha256"][d]:
                raise ValueError("Predictions changed after being frozen")
            results[d] = score(json.loads(data["expected.json"]), load(file), req, prods, seed=20261201)
    _exclusive(out, (json.dumps(results, ensure_ascii=False, indent=2) + "\n").encode())


def lock_predictions(directory, selected):
    """Run on the prediction machine. No oracle or custody key is required."""
    plan = load(selected)
    for field in ("variant", "settings_sha256", "dev_report_sha256", "regime", "model"):
        if not isinstance(plan.get(field), str) or not plan[field].strip():
            raise ValueError("Missing selected-arm provenance: " + field)
    locked = dict(corpus_sha256=digest(MANIFEST), selection=plan, selection_sha256=digest(selected),
                  predictions_sha256={d: digest(directory / (d + ".json")) for d in DOMAINS})
    _exclusive(directory / "predictions.lock.json", (json.dumps(locked, indent=2) + "\n").encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    archive_cmd = sub.add_parser("export-inputs")
    archive_cmd.add_argument("--out", type=Path, required=True)
    restore_cmd = sub.add_parser("restore-private")
    restore_cmd.add_argument("--out", type=Path, required=True)
    score_cmd = sub.add_parser("score")
    score_cmd.add_argument("--lock", type=Path, required=True)
    score_cmd.add_argument("--out", type=Path, required=True)
    for cmd in (score_cmd, archive_cmd, restore_cmd):
        cmd.add_argument("--archive", type=Path, default=SEALED)
        cmd.add_argument("--key-file", type=Path, required=True)
    pick = sub.add_parser("lock-predictions")
    pick.add_argument("--directory", type=Path, required=True)
    pick.add_argument("--selection", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "export-inputs":
        export_inputs(args.archive, args.key_file, args.out)
    elif args.action == "restore-private":
        restore_private(args.archive, args.key_file, args.out)
    elif args.action == "score":
        score_predictions(args.archive, args.key_file, args.lock, args.out)
    else:
        lock_predictions(args.directory, args.selection)
