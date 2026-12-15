"""Build a user scope lab MSI without updating any remote access services."""
import os,subprocess,uuid,xml.etree.ElementTree as ET
from pathlib import Path
from component import install
def guid(name):return str(uuid.uuid5(uuid.NAMESPACE_URL,'https://opslinx.de/lab/'+name)).upper()
def tag(parent,name,**attrs):return ET.SubElement(parent,name,{k:str(v) for k,v in attrs.items()})
w=ET.Element('Wix',xmlns='http://schemas.microsoft.com/wix/2006/wi')
p=tag(w,'Product',Name='OpsTalX Outlook Lab',Id=guid('test1'),UpgradeCode=guid('tests'),Version='1.0.0',Manufacturer='g3 NetworX',Language=1031)
tag(p,'Package',Id='*',InstallScope='perUser',InstallPrivileges='limited',Platform='x64',InstallerVersion=500,Compressed='yes')
tag(p,'MediaTemplate',EmbedCab='yes')
d=tag(tag(p,'Directory',Id='TARGETDIR',Name='SourceDir'),'Directory',Id='LocalAppDataFolder')
install(tag,guid,d,tag(p,'Feature',Id='Test',Title='OpsTalX',Level=1),True)
out=Path(__file__).resolve().parent.parent/'msi/calendar'
ET.ElementTree(w).write(out/'Lab.wxs',encoding='utf-8',xml_declaration=True)
bin=Path(os.environ['WIX'])/'bin'
subprocess.run([bin/'candle.exe','-arch','x64','Lab.wxs'],cwd=out,check=True)
subprocess.run([bin/'light.exe','-sice:ICE38','-sice:ICE64','-sice:ICE57','Lab.wixobj'],cwd=out,check=True)
