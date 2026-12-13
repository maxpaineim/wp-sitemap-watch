"""Build and check local release candidates without publishing them."""
import argparse
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

FILES = {
    'pyproject.toml', 'LICENSE', 'MANIFEST.in', 'README.md', 'CHANGELOG.md',
    'CONTRIBUTING.md', 'SECURITY.md', 'tools/release.py', 'tools/__init__.py',
    'examples/demo.py', 'examples/__init__.py', 'tests/test_cli.py',
    'tests/test_watch.py', 'tests/test_distribution.py',
    *(f'wp_sitemap_watch/{name}.py' for name in (
        '__init__', '__main__', 'cli', 'core', 'sitemaps', 'transport', 'wordpress')),
}
GENERATED = {'PKG-INFO', 'setup.cfg'} | {
    'wp_sitemap_watch.egg-info/' + name for name in (
        'PKG-INFO', 'SOURCES.txt', 'dependency_links.txt', 'entry_points.txt', 'top_level.txt')
}


def normalize(raw, final):
    """Copy only files and directories, stripping workstation-specific metadata."""
    with tarfile.open(fileobj=raw, mode="r:gz") as src, tarfile.open(
        fileobj=final, mode="w:gz", format=tarfile.USTAR_FORMAT
    ) as dst:
        for item in src:
            path = PurePosixPath(item.name)
            if path.is_absolute() or ".." in path.parts or not (item.isfile() or item.isdir()):
                raise ValueError("Unsafe archive entry")
            clean = tarfile.TarInfo(item.name)
            clean.type = item.type
            clean.mode = 0o755 if item.isdir() else 0o644
            clean.size = item.size
            dst.addfile(clean, src.extractfile(item) if item.isfile() else None)


def audit_source(stream):
    """Reject local ownership and any file outside the public source manifest."""
    with tarfile.open(fileobj=stream, mode='r:gz') as archive:
        members = archive.getmembers()
        owners = sum(bool(m.uid or m.gid or m.uname or m.gname) for m in members)
        if owners:
            raise ValueError(f'Local ownership metadata: {owners}/{len(members)} entries')
        found = set()
        for item in members:
            path = PurePosixPath(item.name)
            if item.pax_headers or path.is_absolute() or '..' in path.parts:
                raise ValueError('Unexpected metadata or path')
            if item.isdir():
                continue
            name = '/'.join(path.parts[1:])
            if not item.isfile() or name not in FILES | GENERATED or name in found:
                raise ValueError('Unexpected source entry')
            found.add(name)
        if not FILES <= found:
            raise ValueError('Incomplete source archive')
        return len(members)


def build(output):
    """Stage an allowlisted copy. Test the actual sdist and wheel outside the checkout."""
    from setuptools import build_meta

    root = Path(__file__).resolve().parents[1]
    version = tomllib.loads((root / 'pyproject.toml').read_text('utf-8'))['project']['version']
    work = Path(tempfile.mkdtemp(prefix='wpsw-release-')).resolve()
    stage = work / 'stage'
    for name in sorted(FILES):
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target)
    with contextlib.chdir(stage), contextlib.redirect_stdout(io.StringIO()):
        original = work / build_meta.build_sdist(str(work))
    clean = work / 'clean' / original.name
    clean.parent.mkdir()
    with original.open('rb') as raw, clean.open('xb') as final:
        normalize(raw, final)
    with clean.open('rb') as stream:
        print('Source entries verified:', audit_source(stream))
    unpacked = work / 'unpacked'
    with tarfile.open(clean, 'r:gz') as archive:
        # Extract only our public input files, not arbitrary archive paths.
        for member in archive:
            name = '/'.join(PurePosixPath(member.name).parts[1:])
            if name in FILES and member.isfile():
                target = unpacked / name
                target.parent.mkdir(parents=True, exist_ok=True)
                content = archive.extractfile(member).read()
                if content != (root / name).read_bytes():
                    raise ValueError('Unexpected source content')
                target.write_bytes(content)
    with contextlib.chdir(unpacked), contextlib.redirect_stdout(io.StringIO()):
        wheel = work / build_meta.build_wheel(str(work))
    with zipfile.ZipFile(wheel) as archive:
        runtime = {name for name in FILES if name.startswith('wp_sitemap_watch/')}
        metadata = f'wp_sitemap_watch-{version}.dist-info/'
        expected = runtime | {metadata + name for name in (
            'METADATA', 'WHEEL', 'licenses/LICENSE', 'entry_points.txt', 'top_level.txt', 'RECORD')}
        if set(archive.namelist()) != expected or len(archive.namelist()) != len(expected):
            raise ValueError('Unexpected wheel contents')
        if any(archive.read(n) != (root / n).read_bytes() for n in runtime):
            raise ValueError('Wheel does not match source')
        print('Wheel entries verified:', len(expected))
    isolated = work / 'wheel_test'
    for name in ['examples', 'tests', 'tools']:
        shutil.copytree(unpacked / name, isolated / name)
    for cwd, path in [(unpacked, ''), (isolated, str(wheel))]:
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=path, PYTHONNOUSERSITE='1',
                   NO_PROXY='127.0.0.1', no_proxy='127.0.0.1')
        subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'],
                       cwd=cwd, env=env, check=True, timeout=120)
        result = subprocess.check_output([sys.executable, '-m', 'wp_sitemap_watch', '--version'],
                                         cwd=cwd, env=env, text=True, timeout=15)
        if result.strip() != 'wp-sitemap-watch ' + version:
            raise ValueError('Version mismatch')
    output.mkdir(parents=True, exist_ok=False)
    for artifact in [clean, wheel]:
        with (output / artifact.name).open('xb') as stream:
            stream.write(artifact.read_bytes())
        print('Verified candidate:', artifact.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--check', type=Path, help='Check metadata and manifest in a source archive')
    action.add_argument('--build', type=Path, help='Create a new output directory for verified artifacts')
    options = parser.parse_args()
    try:
        if options.build:
            return build(options.build)
        with options.check.open('rb') as stream:
            print('Checked source entries:', audit_source(stream))
    except (ValueError, FileExistsError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
