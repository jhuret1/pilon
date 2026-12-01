import base64
import json

import pytest

from experiments import custody
from experiments.authoring import save


def test_sealed_holdout_exports_only_inputs_and_detects_tampering(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    design = tmp_path / "source"
    design.mkdir()
    files = {}
    hashes = {}
    for domain in custody.DOMAINS:
        hashes[domain] = {}
        for name in custody.FILES:
            path = design / (domain + "-" + name)
            path.write_bytes(("fixture:" + domain + "/" + name).encode())
            files[f"test/{domain}/{name}"] = path
            hashes[domain][name] = custody.digest(path)
    manifest = tmp_path / "corpus.json"
    save(manifest, {"domains": {d: {"test": {"hashes": h}} for d, h in hashes.items()}})
    monkeypatch.setattr(custody, "MANIFEST", manifest)
    archive, key = tmp_path / "sealed.json", tmp_path / "private.key"
    custody.seal(files, archive, key)
    visible = tmp_path / "out"
    custody.export_inputs(archive, key, visible)
    for d in custody.DOMAINS:
        assert {p.name for p in (visible / d).iterdir()} == set(custody.VISIBLE)
    restored = tmp_path / "restored"
    custody.restore_private(archive, key, restored)
    assert all((restored / n).read_bytes() == p.read_bytes() for n, p in files.items())
    with pytest.raises(ValueError):
        custody.seal(files, archive, key)
    from cryptography.exceptions import InvalidTag
    data = json.loads(archive.read_text())
    buf = bytearray(base64.b64decode(data["ciphertext"]))
    buf[-1] ^= 1
    data["ciphertext"] = base64.b64encode(buf).decode()
    save(archive, data)
    with pytest.raises(InvalidTag):
        custody.export_inputs(archive, key, tmp_path / "bad")
