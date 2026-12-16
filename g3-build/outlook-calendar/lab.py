"""Build a user scope lab MSI without updating any remote access services."""
import os,subprocess,uuid,xml.etree.ElementTree as ET,argparse
from pathlib import Path
from component import install
def guid(name):return str(uuid.uuid5(uuid.NAMESPACE_URL,'https://opslinx.de/lab/'+name)).upper()
def tag(parent,name,**attrs):return ET.SubElement(parent,name,{k:str(v) for k,v in attrs.items()})
w=ET.Element('Wix',xmlns='http://schemas.microsoft.com/wix/2006/wi')
parser=argparse.ArgumentParser()
parser.add_argument('--build',type=int,default=0)
parser.add_argument('--upgrade-test', action='store_true')
args=parser.parse_args()
version='1.0.'+str(args.build)
p=tag(w,'Product',Name='OpsTalX Outlook Lab',Id=guid('test1' if not args.build else 'test-'+version),UpgradeCode=guid('tests'),Version=version,Manufacturer='g3 NetworX',Language=1031)
tag(p,'Package',Id='*',InstallScope='perUser',InstallPrivileges='limited',Platform='x64',InstallerVersion=500,Compressed='yes')
tag(p,'MediaTemplate',EmbedCab='yes')
tag(p,'MajorUpgrade',DowngradeErrorMessage='Newer lab package installed',Schedule='afterInstallInitialize')
tag(p,'Property',Id='MSIRESTARTMANAGERCONTROL',Value='Disable')
tag(p,'Property',Id='REBOOT',Value='ReallySuppress')
tag(p,'Property',Id='REINSTALLMODE',Value='amus')
d=tag(tag(p,'Directory',Id='TARGETDIR',Name='SourceDir'),'Directory',Id='LocalAppDataFolder')
install(tag,guid,d,tag(p,'Feature',Id='Test',Title='OpsTalX',Level=1),True,version if args.build else None)
if args.upgrade_test:
    d.find('Directory').set('Name','OpsTalX Outlook Upgrade Lab')
out=Path(__file__).resolve().parent.parent/'msi/calendar'
ET.ElementTree(w).write(out/'Lab.wxs',encoding='utf-8',xml_declaration=True)
bin=Path(os.environ['WIX'])/'bin'
subprocess.run([bin/'candle.exe','-arch','x64','Lab.wxs'],cwd=out,check=True)
subprocess.run([bin/'light.exe','-sice:ICE38','-sice:ICE64','-sice:ICE57','Lab.wixobj'],cwd=out,check=True)
