"""Shared classic Outlook component, same location and component IDs for both products."""
from pathlib import Path
import subprocess
def build():
    subprocess.run(['powershell.exe','-NoProfile','-File',str(Path(__file__).with_name('build.ps1'))],check=True)

def install(tag,guid,parent,feature,lab=False):
    base=Path(__file__).resolve().parent
    src=base.parent/'msi/calendar'
    root='HKCU' if lab else 'HKLM'
    app=tag(parent,'Directory',Id='OpsTalXCalendarDir',Name='OpsTalX Outlook')
    for index,name in enumerate(('OpsTalX.Calendar.dll','Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll','WebView2Loader.dll','OpsTalX.Booking.exe')):
        cid='CalendarPart'+str(index)
        c=tag(app,'Component',Id=cid,Guid=guid('calendar/'+root+'/'+name),Win64='yes')
        tag(feature,'ComponentRef',Id=cid)
        tag(c,'File',Id=cid+'File',Name=name,Source=str(src/name),KeyPath='yes')
        if index: continue
        def value(key,data,label=None,kind='string'):
            tag(c,'RegistryValue',Root=root,Key='Software\\'+key,Value=data,Type=kind,**({'Name':label} if label else {}))
        prog='OpsTalX.Calendar'
        cls='{98A667AA-6CFB-4CC2-80C4-778BFF872F91}'
        path='Classes\\CLSID\\'+cls
        value('Classes\\'+prog+'\\CLSID',cls)
        value(path,prog)
        value(path+'\\ProgId',prog)
        server=path+'\\InprocServer32'
        value(server,'mscoree.dll')
        value(server,'Both','ThreadingModel')
        value(server,prog,'Class')
        value(server,'OpsTalX.Calendar, Version=1.0.0.0, Culture=neutral, PublicKeyToken=null','Assembly')
        value(server,'v4.0.30319','RuntimeVersion')
        value(server,'file:///[#CalendarPart0File]','CodeBase')
        key='Microsoft\\Office\\Outlook\\Addins\\'+prog
        value(key,'OpsTalX-Konferenz','FriendlyName')
        value(key,'Videokonferenzen im Outlook-Termin planen','Description')
        value(key,3,'LoadBehavior','integer')
