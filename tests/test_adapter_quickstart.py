"""First-run errors and visible evidence in the adapter quickstart."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('meili_checker', ROOT / 'scripts/check_meilisearch.py')
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def test_meili_report_preserves_source_and_escapes_markup(tmp_path):
    text = 'Café 🔧\r\n<script>not code</script>'
    snapshot = dict(model={'category': 'Tools'}, records=[dict(text=text)], manifest=dict(coverage=dict(
        field_statistics={'/power': dict(observed_values=['corded', 'cordless'], null_documents=1, missing_documents=1)})))
    report = Path(checker.export_snapshot(snapshot, tmp_path/'new'))
    assert report.exists()
    data = json.loads((report.parent/'records.json').read_text(encoding='utf-8'))
    assert data[0]['text'] == text
    html = report.read_text(encoding='utf-8')
    assert '<script>not code</script>' not in html
    assert '&lt;script&gt;' in html and 'No model was invoked' in html


@pytest.mark.parametrize('url', ['https://example.com', 'http://user:pass@127.0.0.1',
                               'http://127.0.0.1/proxy', 'http://127.0.0.1?query=x'])
def test_fixture_rejects_nonlocal_or_ambiguous_destinations_before_access(monkeypatch, url):
    monkeypatch.setattr(checker, 'build_opener', lambda *a: pytest.fail('must not construct network client'))
    with pytest.raises(ValueError, match='loopback'):
        checker.check(url)


def test_missing_langchain_extra_gives_install_command():
    result = subprocess.run([sys.executable, '-I', '-S', str(ROOT/'examples/langchain/offline_demo.py'), '--help'],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode != 0
    assert 'pip install -e ".[langchain]"' in result.stderr
    assert 'Traceback' not in result.stderr
