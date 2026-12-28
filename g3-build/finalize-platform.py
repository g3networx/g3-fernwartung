"""Validate build provenance and finalize platform metadata on native runners."""
from pathlib import Path
import os,sys,json,hashlib,subprocess,shutil,plistlib,tempfile,struct,time,re,platform as pyplatform
kind,arch=sys.argv[1:];version=os.environ.get('VERSION','1.5.0-g3.27');root=Path.cwd();inputs=root/'input';out=root/'verified';out.mkdir(exist_ok=True)
provenance=list(inputs.glob('platform-provenance-*.json'));assert len(provenance)==1,'Exactly one source provenance record required'
source=json.loads(provenance[0].read_text());version=source.get('version',version);assert source['arch']==arch and source['platform']==kind
core_version, separator, _ = version.partition('-g3.')
assert separator and re.fullmatch(r'\d+\.\d+\.\d+', core_version), 'Invalid release core version'
core_version_line = re.compile(r'(?m)^' + re.escape(core_version) + r'\s*$')
assert str(source['run_id'])==os.environ['SOURCE_RUN'],'Wrong source run'
for f in source['files']:
 p=inputs/f['file'];assert p.name==f['file'] and p.is_file();assert hashlib.sha256(p.read_bytes()).hexdigest()==f['sha256'],'Source artifact hash mismatch'
checks=[];packaging_adjustments=[];publicly_trusted_signature=False;corresponding_source=None
def run(args,**kw):return subprocess.run(args,check=True,**kw)

def notarize(payload, staple_target, credentials, receipt_path):
 with tempfile.TemporaryDirectory() as notary_dir:
  key=Path(notary_dir)/'notary.p8'
  key.touch(mode=0o600)
  key.write_text(credentials['API_KEY'])
  result=subprocess.check_output([
   'xcrun','notarytool','submit',str(payload),'--key',str(key),
   '--key-id',credentials['KEY_ID'],'--issuer',credentials['ISSUER'],
   '--wait','--output-format','json',
  ],text=True,timeout=1500)
 receipt=json.loads(result)
 receipt_path.write_text(json.dumps({key:receipt.get(key) for key in ('id','status')},indent=2))
 if receipt.get('status')!='Accepted':
  raise RuntimeError(f"Apple notarization returned {receipt.get('status')} for submission {receipt.get('id')}")
 run(['xcrun','stapler','staple',str(staple_target)])
 run(['xcrun','stapler','validate',str(staple_target)])

if kind=='linux':
 packages=list(inputs.glob('*.deb'));assert len(packages)==1
 run([sys.executable,str(root/'g3-build/repack-linux.py'),str(packages[0])],cwd=out,env=dict(os.environ,VERSION=version))
 package=next(out.glob('*.deb'))
 fields=subprocess.check_output(['dpkg-deb','-f',str(package),'Package','Version','Architecture'],text=True);assert 'g3fernwartung' in fields and version in fields and {'x86_64':'amd64','aarch64':'arm64'}[arch] in fields
 with tempfile.TemporaryDirectory() as temp:
  unpacked=Path(temp);run(['dpkg-deb','-R',str(package),temp]);exe=unpacked/'usr/share/g3fernwartung/g3fernwartung';data=exe.read_bytes();assert data[:4]==b'\x7fELF' and data[4]==2 and struct.unpack('<H',data[18:20])[0]=={'x86_64':62,'aarch64':183}[arch]
  for p in (unpacked/'DEBIAN').iterdir():
   if p.name in ['postinst','prerm','postrm','preinst']:run(['bash','-n',str(p)])
  desktop=(unpacked/'usr/share/applications/g3fernwartung-link.desktop').read_text()
  assert 'g3fernwartung' in desktop and 'Name=g3 OpsLinX' in desktop
  assert not (unpacked/'usr/share/rustdesk').exists()
 checks+=['Debian metadata/version/architecture','ELF machine architecture','maintainer script syntax','g3 OpsLinX launcher branding','isolated namespace and URI registration']
 # Native container smoke test. This cannot alter a customer or runner host installation.
 cmd="""apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y /packages/*.deb xvfb xauth dbus-x11 imagemagick libegl1-mesa libgles2-mesa
/usr/bin/g3fernwartung --version
mkdir -p /tmp/g3-runtime; chmod 700 /tmp/g3-runtime
export XDG_RUNTIME_DIR=/tmp/g3-runtime LIBGL_ALWAYS_SOFTWARE=1
dbus-run-session -- xvfb-run -a bash -ec '/usr/bin/g3fernwartung > /evidence/gui-smoke.log 2>&1 & client_pid=$!; sleep 10; kill -0 "$client_pid"; import -window root /evidence/client-preview.png; kill "$client_pid"; wait "$client_pid" || true'
"""
 result=subprocess.run(['docker','run','--rm','-v',str(out)+':/packages:ro','-v',str(out)+':/evidence','ubuntu:22.04','bash','-ec',cmd],text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 (out/'install-smoke.log').write_text(result.stdout);assert result.returncode==0,'Container install/version smoke failed';assert core_version_line.search(result.stdout),'Unexpected Linux core version'
 checks+=['Ubuntu 22.04 native container install and executable --version','native GUI stays running for 10 seconds in Xvfb; screenshot captured']
else:
 packages=list(inputs.glob('*.dmg'));assert len(packages)==1
 with tempfile.TemporaryDirectory() as temp:
  mount=Path(temp)/'mount';mount.mkdir();run(['hdiutil','attach',str(packages[0]),'-readonly','-nobrowse','-mountpoint',str(mount)])
  try:
   apps=list(mount.glob('*.app'));assert len(apps)==1
   app=out/'g3Fernwartung.app';run(['ditto',str(apps[0]),str(app)])
  finally:run(['hdiutil','detach',str(mount)])
 info=app/'Contents/Info.plist';data=plistlib.loads(info.read_bytes());data['CFBundleIdentifier']='de.g3networx.fernwartung';data['CFBundleName']='g3 OpsLinX';data['CFBundleDisplayName']='g3 OpsLinX';data['G3BuildVersion']=version;data['CFBundleURLTypes']=[{'CFBundleTypeRole':'Editor','CFBundleURLName':'de.g3networx.fernwartung','CFBundleURLSchemes':['g3fernwartung']}];info.write_bytes(plistlib.dumps(data))
 if os.environ.get('G3_MACOS_BUILD_NUMBER') or os.environ.get('OPSLINX_MACOS_SIGNING_IDENTITY'):
  expected_build=version.rsplit('.',1)[-1]
  assert expected_build.isascii() and expected_build.isdecimal() and data['CFBundleVersion']==expected_build, 'Bundle build number disagrees with release provenance'
  assert os.environ.get('G3_MACOS_BUILD_NUMBER',expected_build)==expected_build, 'Build environment disagrees with release provenance'
  checks+=['CFBundleVersion matches the release build number']
 from runpy import run_path
 packaging_adjustments=run_path(str(root/'g3-build/macos-prune-swift.py'))['prune'](app,arch)
 minimum=run_path(str(root/'g3-build/macos-minimum.py'))['bundle_minimum'](app,arch)
 if packaging_adjustments:
  assert tuple(map(int,minimum.split('.'))) >= (11,0), 'ARM system Swift runtime baseline required'
  checks+=['Removed only dependency-verified unreferenced x86_64 Swift back-deployment shims from ARM package']
 data['LSMinimumSystemVersion']=minimum;info.write_bytes(plistlib.dumps(data))
 assert data['CFBundleName']=='g3 OpsLinX' and data['CFBundleDisplayName']=='g3 OpsLinX'
 checks+=['g3 OpsLinX Finder bundle branding','Bundle minimum aligned with all Mach-O deployment targets (not an older-OS runtime test)']
 # Compile the menu against the renamed Swift module, not the upstream product name.
 xib=out/'MainMenu.xib';xib.write_text((root/'flutter/macos/Runner/Base.lproj/MainMenu.xib').read_text().replace('customModule="RustDesk"','customModule="g3Fernwartung"'))
 run(['ibtool','--module','g3Fernwartung','--compile',str(app/'Contents/Resources/Base.lproj/MainMenu.nib'),str(xib)]);xib.unlink()
 exe=app/'Contents/MacOS'/data['CFBundleExecutable'];machine=subprocess.check_output(['lipo','-archs',str(exe)],text=True).strip();assert {'x86_64':'x86_64','aarch64':'arm64'}[arch] in machine
 # Verify every committed native wire export used by the generated Dart bridge.
 native=app/'Contents/Frameworks/liblibrustdesk.dylib'
 exports=subprocess.check_output(['nm','-gU',str(native)],text=True)
 expected=re.findall(r'pub extern "C" fn (\w+)\(', (root/'src/bridge_generated.io.rs').read_text())
 assert all('_'+name in exports for name in expected),'Native bridge export missing'
 signing_identity=os.environ.get('OPSLINX_MACOS_SIGNING_IDENTITY')
 if source['source_commit']==os.environ['GITHUB_SHA']:
  corresponding_source=run_path(str(root/'g3-build/macos-corresponding-source.py'))['package_source'](root,out,source)
  checks+=['Corresponding source, submodule and release notices packaged']
 if signing_identity:
  assert corresponding_source, 'Prepare the exact corresponding source before signing and notarization'
  assert signing_identity.startswith('Developer ID Application: '), 'An Apple Developer ID Application identity is required'
  notary_credentials={key:os.environ.pop(f'OPSLINX_MACOS_NOTARY_{key}') for key in ('API_KEY','KEY_ID','ISSUER')}
  assert all(notary_credentials.values()), 'Complete Apple notarization credentials are required'
  run(['bash',str(root/'.github/scripts/sign-macos-app.sh'),str(app),signing_identity,str(root/'flutter/macos/Runner/Release.entitlements')])
  with tempfile.TemporaryDirectory() as app_archive:
   archive=Path(app_archive)/'OpsLinX.zip'
   run(['ditto','-c','-k','--keepParent',str(app),str(archive)])
   notarize(archive,app,notary_credentials,out/'notary-app.json')
  run(['spctl','--assess','--type','execute',str(app)])
  checks+=['Apple Developer ID signature and stapled notarization']
 else:
  run(['codesign','--force','--deep','--sign','-',str(app)])
  checks+=['Local ad-hoc integrity signature for lab use']
 run(['codesign','--verify','--deep','--strict',str(app)])
 if not signing_identity:
  result=subprocess.run([str(exe),'--version'],text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=30);(out/'launch-smoke.log').write_text(result.stdout);assert result.returncode==0 and core_version_line.search(result.stdout),'Native macOS executable smoke failed'
  with (out/'gui-smoke.log').open('w') as log:
   gui=subprocess.Popen([str(exe)],stdout=log,stderr=subprocess.STDOUT)
   try:
    time.sleep(10);assert gui.poll() is None,'macOS GUI exited during startup'
    run(['screencapture','-x',str(out/'client-preview.png')])
   finally:
    if gui.poll() is None:gui.terminate();gui.wait(timeout=15)
  checks+=['native --version launch', 'native GUI stays running for 10 seconds; screenshot captured']
 checks+=['all committed Rust wire symbols exported']
 dmg=out/f'g3-OpsLinX-{version}-macos-{arch}.dmg';stage=out/'dmg-stage';stage.mkdir();run(['ditto',str(app),str(stage/app.name)]);(stage/'Applications').symlink_to('/Applications')
 if corresponding_source:
  shutil.copyfile(root/'LICENCE',stage/'AGPL-3.0.txt')
  shutil.copyfile(out/'Quellcode und Lizenz.txt',stage/'Quellcode und Lizenz.txt')
 run(['hdiutil','create','-volname','g3 OpsLinX','-srcfolder',str(stage),'-ov','-format','UDZO',str(dmg)]);shutil.rmtree(stage);shutil.rmtree(app)
 if signing_identity:
  run(['codesign','--sign',signing_identity,'--timestamp',str(dmg)])
  notarize(dmg,dmg,notary_credentials,out/'notary-dmg.json')
  run(['codesign','--verify','--strict',str(dmg)])
  run(['spctl','-a','-t','open','--context','context:primary-signature',str(dmg)])
  publicly_trusted_signature=True
  checks+=['Developer ID-signed DMG and stapled Gatekeeper ticket']
 checks+=['Mach-O native architecture','g3 URL registration','bundle identifier']
files=list(out.glob('*.deb' if kind=='linux' else '*.dmg'));assert len(files)==1
record={'version':version,'platform':kind,'arch':arch,'source':source,'finalization_commit':os.environ['GITHUB_SHA'],'finalization_run':os.environ['GITHUB_RUN_ID'],'checks':checks,'packaging_adjustments':packaging_adjustments,'publicly_trusted_signature':publicly_trusted_signature,'interactive_connection_acceptance':False,'tested_os':('Ubuntu 22.04' if kind=='linux' else 'macOS '+pyplatform.mac_ver()[0]),'configured_minimum_os':(data.get('LSMinimumSystemVersion') if kind=='macos' else None),'files':[{'file':p.name,'size':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}for p in files]}
if corresponding_source:
 record['corresponding_source']=corresponding_source
checksum_files=record['files']+([corresponding_source] if corresponding_source else [])
(out/'validation.json').write_text(json.dumps(record,indent=2));(out/'SHA256SUMS').write_text(''.join(f"{f['sha256']}  {f['file']}\n" for f in checksum_files))
