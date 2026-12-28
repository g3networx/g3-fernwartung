"""Package the matching public macOS source and notices from the exact checkout."""

import hashlib
import io
import json
import subprocess
import zipfile


def package_source(root, out, record):
    commit = record['source_commit']
    version = record['version']
    submodule = subprocess.check_output(
        ['git', '-C', str(root), 'rev-parse', commit + ':libs/hbb_common'], text=True
    ).strip()
    name = f'g3-OpsLinX-source-{version}-complete-{commit[:7]}.zip'
    target = out / name
    with target.open('wb') as stream:
        subprocess.run(['git', 'archive', '--format=zip', commit], cwd=root, stdout=stream, check=True)
    common = subprocess.check_output(
        ['git', 'archive', '--format=zip', '--prefix=libs/hbb_common/', submodule],
        cwd=root / 'libs/hbb_common',
    )
    with zipfile.ZipFile(target, 'a', zipfile.ZIP_DEFLATED) as result, zipfile.ZipFile(io.BytesIO(common)) as dependency:
        for item in dependency.infolist():
            if not item.is_dir() or item.filename != 'libs/hbb_common/':
                result.writestr(item, dependency.read(item))
        assert not any(path.lower().endswith(('.pfx', '.p12', '.jks', '.key', '.keystore')) for path in result.namelist())
        result.writestr('G3-RELEASE-SOURCE.json', json.dumps(dict(source_commit=commit, submodule_commit=submodule)))
        for filename in ('LICENCE', 'Cargo.lock', 'flutter/pubspec.lock', '.github/workflows/g3-platforms.yml', 'g3-build/hbb-common.patch'):
            result.getinfo(filename)
    sha256 = hashlib.sha256(target.read_bytes()).hexdigest()
    (out / 'Quellcode und Lizenz.txt').write_text(
        f'g3 OpsLinX {version}\n\n'
        'OpsLinX ist eine modifizierte Fassung von RustDesk.\n'
        'Copyright: RustDesk-Mitwirkende, Purslane Tech Pte. Ltd. und g3 NetworX UG & Co. KG.\n'
        'GNU Affero General Public License Version 3. Der vollständige Lizenztext liegt als AGPL-3.0.txt bei.\n'
        'Die Software wird ohne Gewährleistung bereitgestellt, soweit gesetzlich zulässig.\n\n'
        'Zugehöriger Quellcode mit Bauanleitung, Buildskripten und Submodul:\n'
        f'https://linx.g3nx.net/static/opslinx-macos-source/{name}\n'
        f'SHA-256: {sha256}\n'
        f'Git-Commit: {commit}\n'
        f'hbb_common: {submodule}\n'
        'Bauanleitung: g3-build/PLATFORMS.md. Rust-, Flutter-, CocoaPods- und\n'
        'vcpkg-Abhängigkeiten sind in den Buildskripten und Lockdateien fixiert.\n',
        encoding='utf-8',
    )
    return dict(file=name, size=target.stat().st_size, sha256=sha256)
