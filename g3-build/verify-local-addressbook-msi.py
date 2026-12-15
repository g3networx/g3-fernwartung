"""Read embedded cabinets without executing Windows Installer actions."""
from pathlib import Path
import ctypes as c, hashlib, json, subprocess

folder=Path.cwd();stage=folder/'outputs';out=folder/'work/msi-readonly-verification';out.mkdir(parents=True,exist_ok=True)
metadata=json.loads((folder/'g3-build/local-addressbook-release.json').read_text());version=metadata['version'];expected_version=metadata['windowsVersion']
msi=c.WinDLL('msi');handle=c.c_uint
msi.MsiOpenDatabaseW.argtypes=[c.c_wchar_p,c.c_wchar_p,c.POINTER(handle)]
msi.MsiDatabaseOpenViewW.argtypes=[handle,c.c_wchar_p,c.POINTER(handle)]
msi.MsiViewExecute.argtypes=[handle,handle]
msi.MsiViewFetch.argtypes=[handle,c.POINTER(handle)]
msi.MsiRecordGetStringW.argtypes=[handle,c.c_uint,c.c_wchar_p,c.POINTER(c.c_uint)]
msi.MsiRecordReadStream.argtypes=[handle,c.c_uint,c.c_void_p,c.POINTER(c.c_uint)]
def ok(r):
 if r:raise RuntimeError('MSI readonly API error '+str(r))
def string(r,n):
 size=c.c_uint(4096);b=c.create_unicode_buffer(4096);ok(msi.MsiRecordGetStringW(r,n,b,c.byref(size)));return b.value
def exports(data):
 import struct
 def u16(n):return struct.unpack_from('<H',data,n)[0]
 def u32(n):return struct.unpack_from('<I',data,n)[0]
 pe=u32(0x3c);assert data[pe:pe+4]==b'PE\0\0'
 count=u16(pe+6);optional=pe+24;magic=u16(optional);assert magic in (0x20b,0x10b)
 sections=optional+u16(pe+20)
 def offset(rva):
  for i in range(count):
   sec=sections+40*i;va=u32(sec+12);size=max(u32(sec+8),u32(sec+16))
   if va<=rva<va+size:
    result=u32(sec+20)+rva-va;assert result<len(data);return result
  raise RuntimeError('Unmapped PE export address')
 directory=offset(u32(optional+(112 if magic==0x20b else 96)))
 names=u32(directory+24);assert names<=65536;table=offset(u32(directory+32));result=set()
 for i in range(names):
  begin=offset(u32(table+4*i));end=data.find(b'\0',begin,begin+256);assert end>begin
  result.add(data[begin:end].decode('ascii'))
 return result
proof={};required_exports={'g3_otp_probe_begin','g3_otp_probe_open','g3_otp_probe_free','g3_otp_probe_cancel'}
for kind,file in [('windows','g3-OpsLinX-'+version+'-install.msi'),('host','g3-OpsLinX-Host-'+version+'-host-install.msi')]:
 db=handle();ok(msi.MsiOpenDatabaseW(str(stage/file),None,c.byref(db)))
 def rows(sql):
  v=handle();ok(msi.MsiDatabaseOpenViewW(db,sql,c.byref(v)));ok(msi.MsiViewExecute(v,0))
  try:
   while True:
    r=handle();code=msi.MsiViewFetch(v,c.byref(r))
    if code==259:break
    ok(code)
    try:yield r
    finally:msi.MsiCloseHandle(r)
  finally:msi.MsiCloseHandle(v)
 upgrade_code=[string(r,1) for r in rows("SELECT `Value` FROM `Property` WHERE `Property`='UpgradeCode'")]
 assert len(upgrade_code)==1
 expected_app='g3Host' if kind=='host' else 'g3Fernwartung'
 shortcut_ids=[(string(r,1),string(r,2)) for r in rows('SELECT `PropertyKey`,`PropVariantValue` FROM `MsiShortcutProperty`')]
 assert shortcut_ids==[('System.AppUserModel.ID','g3NetworX.OpsLinX.'+expected_app)],'Shortcut taskbar identity differs from runtime'
 shortcut_targets=[(string(r,1),string(r,2)) for r in rows('SELECT `Target`,`Icon_` FROM `Shortcut`')]
 assert set(shortcut_targets)=={('[INSTALLDIR]'+expected_app+'.exe',''),('[D'+hashlib.sha256((kind+'/Outlook-Kalender').encode()).hexdigest()[:24]+']Outlook-einrichten.html','')}, 'Client and Outlook setup shortcuts must point to the installed files'
 assert len(shortcut_targets)==2
 installed_files={string(row,1).split('|')[-1] for row in rows('SELECT `FileName` FROM `File`')}
 assert {'OpsTalX-Outlook.xml', 'Outlook-einrichten.html'} <= installed_files
 assert [string(r,1) for r in rows('SELECT `Name` FROM `Icon`')]==['G3AppIcon.exe'],'Embedded Programs and Features icon missing'
 services=[(string(r,1),string(r,2),string(r,3)) for r in rows('SELECT `Name`,`Arguments`,`StartType` FROM `ServiceInstall`')]
 assert services==[(expected_app,'--service','2')],'MSI variant or service configuration differs'
 tables={string(r,1) for r in rows('SELECT `Name` FROM `_Tables`')}
 for table in ('Registry','RemoveRegistry'):
  if table in tables:
   assert not any('credentialanchor' in string(r,1).lower() for r in rows('SELECT `Key` FROM `'+table+'`')),'Credential anchor is owned or removed by MSI'
 files={string(r,1):string(r,2).split('|')[-1] for r in rows('SELECT `File`,`FileName` FROM `File`')}
 assert not any('local-addressbook' in name.lower() for name in files.values()),'MSI must not own local user address books'
 product_version=[string(r,1) for r in rows("SELECT `Value` FROM `Property` WHERE `Property`='ProductVersion'")];assert product_version==[expected_version]
 target=out/kind;target.mkdir(exist_ok=True)
 for r in rows('SELECT `Name`,`Data` FROM `_Streams`'):
  data=bytearray()
  while True:
   size=c.c_uint(65536);b=c.create_string_buffer(65536);ok(msi.MsiRecordReadStream(r,2,b,c.byref(size)));data.extend(b.raw[:size.value])
   if not size.value:break
  if not data.startswith(b'MSCF'):continue
  cab=target/'payload.cab';cab.write_bytes(data)
  subprocess.run([str(Path(__import__('os').environ['SystemRoot'])/'System32/expand.exe'),'-F:*',str(cab),str(target)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
 hashes={}
 for fileid,name in files.items():
  p=target/fileid
  if p.exists() and name in ('g3Fernwartung.exe','g3Host-ui.exe','g3Host.exe','librustdesk.dll','dylib_virtual_display.dll','verify-opslinx-package.exe','OpsTalX-Outlook.xml','Outlook-einrichten.html'):
   hashes[name]=hashlib.sha256(p.read_bytes()).hexdigest()
   if name=='librustdesk.dll':assert required_exports<=exports(p.read_bytes()),'OTP receiver exports missing from embedded native runtime'
 for name in ('OpsTalX-Outlook.xml', 'Outlook-einrichten.html'):
  expected_file = folder/'g3-build/outlook-calendar'/name
  assert hashes[name] == hashlib.sha256(expected_file.read_bytes()).hexdigest(), name
 gate_key='Software\\'+expected_app+'\\InstallState\\'+expected_app
 gate_rows=[tuple(string(r,i) for i in range(1,5))
            for r in rows("SELECT \x60Root\x60,\x60Key\x60,\x60Name\x60,\x60Value\x60 FROM \x60Registry\x60 WHERE "
                          "\x60Name\x60='UpdateSessionGateProtocol' OR \x60Name\x60='UpdateSessionGateNativeSha256'")]
 assert set(gate_rows)=={
     ('2',gate_key,'UpdateSessionGateProtocol','#1'),
     ('2',gate_key,'UpdateSessionGateNativeSha256',hashes['librustdesk.dll']),
 }, 'MSI session-gate registration does not match the embedded DLL'
 proof[kind]=dict(productVersion=product_version[0],sha256=hashes,upgradeCode=upgrade_code[0],services=services,localAddressBooksNotOwned=True,credentialAnchorNotOwnedOrRemoved=True,sessionGateProtocol=1)
 msi.MsiCloseHandle(db)
assert proof['windows']['sha256']['g3Fernwartung.exe']==proof['host']['sha256']['g3Host-ui.exe']
assert proof['windows']['upgradeCode']!=proof['host']['upgradeCode']
provenance_file=stage/'g361-release-provenance.json'
provenance=json.loads(provenance_file.read_text(encoding='utf-8-sig'))
expected=provenance['native_sha256']
approved_reuse=(version=='1.5.3-g3.70.20145' and provenance.get('native_reuse_run')=='45221958577'
                and expected=='e71c5f259f28d2bdcc4bd38b6cbc4aa32d958a362f079ab440a7cfd2a2b3dc53')
approved_reuse=approved_reuse or (
    version in ('1.5.3-g3.70.20161','1.5.3-g3.70.20233') and provenance.get('native_reuse_run')=='45562171803'
    and provenance.get('native_source_commit')=='dc4aeef8b0b6bc21f2671150efb96f12952ac2ee'
    and expected=='e5efef83e6618a542d3ea9537f18696aa3b71c22ae64ec5e19f48fa488686b06')
assert (provenance['native_rebuilt'] or approved_reuse) and provenance['source_commit']==__import__('os').environ['GITHUB_SHA']
assert proof['windows']['sha256']['librustdesk.dll']==proof['host']['sha256']['librustdesk.dll']==expected
assert proof['host']['sha256']['g3Host.exe']=='32b98ed09a141e92ac2f2d602401c5e417a1511c7f494824424fe90ff78c03d0'
assert proof['windows']['sha256']['dylib_virtual_display.dll']==proof['host']['sha256']['dylib_virtual_display.dll']
proof['otpNativeExportsVerified']=True
proof['sourceCommit']=__import__('os').environ['GITHUB_SHA']
proof['readOnly']=True
proof['installationExecuted']=False
assert proof['windows']['sha256']['g3Fernwartung.exe']==hashlib.sha256((folder/'flutter/build/windows/x64/runner/Release/rustdesk.exe').read_bytes()).hexdigest()
worker='verify-opslinx-package.exe'
worker_sha=hashlib.sha256((folder/'flutter/build/windows/x64/runner/Release'/worker).read_bytes()).hexdigest()
assert proof['windows']['sha256'][worker]==proof['host']['sha256'][worker]==worker_sha
provenance['managed_update_worker_sha256']=worker_sha
provenance_file.write_text(json.dumps(provenance,indent=2))
(stage/'g361-msi-readonly-verification.json').write_text(json.dumps(proof,indent=2))
print(json.dumps(proof,indent=2))
