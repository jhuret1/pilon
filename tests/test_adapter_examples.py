"""Exercise the snapshot CLI without contacting a source."""

import importlib.util
import json
from pathlib import Path
import sys

import pytest


@pytest.fixture
def cli():
    path = Path(__file__).resolve().parents[1] / 'examples/meilisearch/read_snapshot.py'
    spec = importlib.util.spec_from_file_location('read_snapshot_example', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def source(tmp_path):
    path = tmp_path / 'source.json'
    path.write_text('{"kind": "meilisearch"}', encoding='utf-8-sig')
    return path


@pytest.fixture
def snapshot():
    return {
        'schema_version': 1,
        'model': {'assignments': []},
        'records': [{'text': '  <p>Café e\u0301 🐘</p>\r\n東京  '}],
        'manifest': {'coverage': {'scanned_documents': 1, 'total_documents': 3},
                     'documents': [{'values': [None, '', [], 1, 1.5, True]}]},
    }


def forbid_reads(monkeypatch, cli):
    def forbidden(*args, **kwargs):
        pytest.fail('Invalid output must be rejected before reading configuration or source')

    monkeypatch.setattr(cli, 'read_meilisearch', forbidden)
    monkeypatch.setattr(Path, 'read_text', forbidden)


def test_snapshot_creates_parents_and_publishes_exact_payload(cli, source, snapshot, tmp_path,
                                                           monkeypatch, capsys):
    output = tmp_path / 'runtime/nested/snapshot.json'
    expected = (json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
    link = cli.os.link
    calls = []

    def read(config):
        assert output.parent.is_dir()
        assert not output.exists()
        calls.append(config)
        return snapshot

    def publish(temporary, destination):
        assert destination == output
        assert not output.exists()
        assert Path(temporary).read_bytes() == expected
        link(temporary, destination)

    monkeypatch.setattr(cli, 'read_meilisearch', read)
    monkeypatch.setattr(cli.os, 'link', publish)
    monkeypatch.setattr(sys, 'argv', ['read_snapshot.py', str(source), '--output', str(output)])
    cli.main()

    assert calls == [{'kind': 'meilisearch'}]
    assert output.read_bytes() == expected
    assert json.loads(output.read_bytes()) == snapshot
    assert list(output.parent.iterdir()) == [output]
    captured = capsys.readouterr()
    assert 'Read 1 of 3 documents; 1 exact text records.' in captured.out
    assert not captured.err


@pytest.mark.parametrize('kind', ['file', 'directory', 'dangling_symlink'])
def test_existing_output_refused_before_any_read(cli, source, tmp_path, monkeypatch, capsys, kind):
    output = tmp_path / 'snapshot.json'
    if kind == 'directory':
        output.mkdir()
    elif kind == 'dangling_symlink':
        try:
            output.symlink_to(tmp_path / 'missing.json')
        except (OSError, NotImplementedError):
            pytest.skip('Creating symlinks is not permitted on this host')
    else:
        output.write_bytes(b'original')
    forbid_reads(monkeypatch, cli)

    with pytest.raises(SystemExit) as error:
        cli.main([str(source), '--output', str(output)])

    assert error.value.code == 2
    assert 'Output already exists' in capsys.readouterr().err
    if kind == 'file':
        assert output.read_bytes() == b'original'
    elif kind == 'directory':
        assert output.is_dir()
    else:
        assert output.is_symlink() and not output.exists()


def test_file_as_parent_refused_before_any_read(cli, source, tmp_path, monkeypatch, capsys):
    parent = tmp_path / 'not-a-directory'
    parent.write_bytes(b'original')
    forbid_reads(monkeypatch, cli)

    with pytest.raises(SystemExit) as error:
        cli.main([str(source), '--output', str(parent / 'snapshot.json')])

    assert error.value.code == 1
    assert 'output' in capsys.readouterr().err
    assert parent.read_bytes() == b'original'


@pytest.mark.parametrize('stage', ['stat', 'mkdir', 'open'])
def test_output_permission_failure_is_safe_and_precedes_reads(cli, source, tmp_path,
                                                            monkeypatch, capsys, stage):
    output = tmp_path / 'snapshot.json'

    def denied(*args, **kwargs):
        raise PermissionError('SECRET private path')

    with monkeypatch.context() as patch:
        forbid_reads(patch, cli)
        patch.setattr(Path, {'stat': 'lstat', 'mkdir': 'mkdir', 'open': 'open'}[stage], denied)
        with pytest.raises(SystemExit) as error:
            cli.main([str(source), '--output', str(output)])

    assert error.value.code == 1
    captured = capsys.readouterr()
    assert 'output' in captured.err and 'permissions' in captured.err
    assert 'SECRET' not in captured.err and 'Traceback' not in captured.err
    assert not captured.out
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize('stage', ['write', 'close', 'link'])
def test_output_failure_never_leaves_partial_file(cli, source, snapshot, tmp_path,
                                                monkeypatch, capsys, stage):
    output = tmp_path / 'snapshot.json'
    monkeypatch.setattr(cli, 'read_meilisearch', lambda config: snapshot)
    original_open = Path.open

    class FailingStream:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def write(self, payload):
            assert not output.exists()
            if stage == 'write':
                self.stream.write(payload[:20])
                self.stream.flush()
                raise OSError('SECRET disk failure')
            return self.stream.write(payload)

        def __exit__(self, *exc):
            self.stream.close()
            if stage == 'close':
                raise OSError('SECRET flush failure')

    def open_stream(path, mode='r', **kwargs):
        stream = original_open(path, mode, **kwargs)
        return FailingStream(stream) if mode == 'x' else stream

    def denied_link(*args):
        raise OSError('SECRET hard-link failure')

    monkeypatch.setattr(Path, 'open', open_stream)
    if stage == 'link':
        monkeypatch.setattr(cli.os, 'link', denied_link)
    with pytest.raises(SystemExit) as error:
        cli.main([str(source), '--output', str(output)])

    assert error.value.code == 1
    captured = capsys.readouterr()
    assert 'Could not write output' in captured.err
    assert 'SECRET' not in captured.err and 'Traceback' not in captured.err
    assert not captured.out
    assert list(tmp_path.iterdir()) == [source]


def test_concurrent_output_is_not_overwritten(cli, source, snapshot, tmp_path, monkeypatch, capsys):
    output = tmp_path / 'snapshot.json'

    def read(config):
        output.write_bytes(b'concurrent writer')
        return snapshot

    monkeypatch.setattr(cli, 'read_meilisearch', read)
    with pytest.raises(SystemExit) as error:
        cli.main([str(source), '--output', str(output)])

    assert error.value.code == 2
    assert 'Output already exists' in capsys.readouterr().err
    assert output.read_bytes() == b'concurrent writer'
    assert set(tmp_path.iterdir()) == {source, output}


@pytest.mark.parametrize('failure', ['config', 'source', 'serialization'])
def test_source_failure_is_safe_and_cleans_up(cli, source, snapshot, tmp_path,
                                            monkeypatch, capsys, failure):
    output = tmp_path / 'snapshot.json'
    if failure == 'config':
        source.write_text('SECRET invalid JSON', encoding='utf-8')
    if failure == 'serialization':
        snapshot['invalid'] = float('nan')

    def read(config):
        if failure == 'config':
            pytest.fail('Invalid configuration must not contact the source')
        if failure == 'source':
            raise ValueError('SECRET source response')
        return snapshot

    monkeypatch.setattr(cli, 'read_meilisearch', read)
    with pytest.raises(SystemExit) as error:
        cli.main([str(source), '--output', str(output)])

    assert error.value.code == 1
    captured = capsys.readouterr()
    assert 'Could not read the source snapshot' in captured.err
    assert 'SECRET' not in captured.err and 'Traceback' not in captured.err
    assert not captured.out
    assert list(tmp_path.iterdir()) == [source]
