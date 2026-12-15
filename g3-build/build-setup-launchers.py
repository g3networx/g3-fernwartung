import pathlib,json,hashlib,subprocess,uuid,argparse,re

root=pathlib.Path.cwd();out=root/'outputs';items={}
parser=argparse.ArgumentParser();parser.add_argument('--kind',choices=['windows','host']);parser.add_argument('--version',default='1.5.0-g3.29');parser.add_argument('--bundle-directory',type=pathlib.Path);options=parser.parse_args()
version=options.version
import runpy
assembly_version=runpy.run_path(str(root/'g3-build/package-version.py'))['windows_version'](version)+'.0'

for kind,name in [('windows','g3-OpsLinX-'+version+'-install'),('host','g3-OpsLinX-Host-'+version+'-host-install')]:
 if options.kind and kind!=options.kind:continue

 msi=out/(name+'.msi');digest=hashlib.sha256(msi.read_bytes()).hexdigest();items[kind+'_msi']={'file':msi.name,'sha256':digest,'size':msi.stat().st_size}

 exe_source=root/'outputs/g3Host.exe' if kind=='host' else root/'flutter/build/windows/x64/runner/Release/rustdesk.exe'
 bundle_name,bundle_hash='',''
 if options.bundle_directory:
  label='Host' if kind=='host' else 'Vollclient'
  build=version.rsplit('.',1)[-1]
  matches=[file for file in options.bundle_directory.glob(f'OpsLinX-{label}-{build}-OpsTalX-*-Sammelinstaller.exe')
           if re.fullmatch(r'OpsLinX-'+label+'-'+re.escape(build)+r'-OpsTalX-[0-9]+\.[0-9]+\.[0-9]+-Sammelinstaller\.exe',file.name)]
  if len(matches)!=1:raise ValueError(f'Expected one signed {label} bundle')
  bundle=matches[0];bundle_name=bundle.name;bundle_hash=hashlib.sha256(bundle.read_bytes()).hexdigest()
 source=(root/'g3-build/SetupBootstrap.cs').read_text(encoding='utf-8').replace('@GATE_DLL_HASHES@',hashlib.sha256((root/'flutter/build/windows/x64/runner/Release/librustdesk.dll').read_bytes()).hexdigest()+(';'+(root/'g3-build/update-gate-native-hashes.txt').read_text(encoding='utf-8').strip().replace('\n',';') if (root/'g3-build/update-gate-native-hashes.txt').exists() else '')).replace('@PRODUCTCODE@','{'+str(uuid.uuid5(uuid.NAMESPACE_URL,'https://g3networx.de/fernwartung/msi/'+kind+'/'+version)).upper()+'}').replace('@KIND@',kind+'_msi').replace('@HASH@',digest).replace('@FILE@',msi.name).replace('@VERSION@',version).replace('@EXEHASH@',hashlib.sha256(exe_source.read_bytes()).hexdigest()).replace('AssemblyVersion("1.5.29.0")','AssemblyVersion("'+assembly_version+'")')
 code=root/'g3-build/msi'/kind/'SetupBootstrap.cs'
 code.write_text(source.replace('@BUNDLE_NAME@',bundle_name).replace('@BUNDLE_HASH@',bundle_hash),encoding='utf-8')

 payload=(root/'flutter/build/windows/x64/runner/Release')
 entries=[]
 for file in sorted(payload.rglob('*')):
  if not file.is_file() or file.suffix.lower() in ('.pdb','.exp','.lib') or file.name=='meta.toml':continue
  rel=file.relative_to(payload).as_posix()
  if rel=='rustdesk.exe':rel='g3Host-ui.exe' if kind=='host' else 'g3Fernwartung.exe'
  entries.append(rel+'\t'+hashlib.sha256(file.read_bytes()).hexdigest())
 for calendar_file in ('OpsTalX-Outlook.xml', 'Outlook-einrichten.html'):
  file = root/'g3-build/outlook-calendar'/calendar_file
  entries.append('Outlook-Kalender/'+calendar_file+'\t'+hashlib.sha256(file.read_bytes()).hexdigest())
 if kind=='host':entries.append('g3Host.exe\t'+hashlib.sha256(exe_source.read_bytes()).hexdigest())
 expected=root/'g3-build/msi'/kind/'expected-payload.tsv';expected.write_text('\n'.join(entries),encoding='utf-8')
 signing=root/'g3-build/codesigning'
 subprocess.run(['C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe','/nologo','/target:winexe','/platform:x64','/optimize+','/reference:System.Windows.Forms.dll','/reference:System.Drawing.dll','/reference:System.ServiceProcess.dll','/reference:System.Security.dll','/resource:'+str(signing/'g3-root-ca.cer')+',g3.signing.root','/resource:'+str(signing/'g3-device-ca.cer')+',g3.signing.issuer','/resource:'+str(expected)+',g3.payload','/resource:'+str(root/'res/g3-brand-original.png')+',g3.brand','/win32icon:flutter/windows/runner/resources/app_icon.ico','/out:'+str(out/(name+'.exe')),str(code),str(signing/'OpsLinXPackageSignature.cs')],check=True)

(out/'msi-items.json').write_text(json.dumps(items,indent=2),encoding='utf-8');print('Visible setup launchers compiled; MSI metadata saved.')

