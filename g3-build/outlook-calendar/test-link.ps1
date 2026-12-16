# Test with an unsaved lab appointment only. No portal request or mail delivery.
$ErrorActionPreference='Stop'
$ol=New-Object -ComObject Outlook.Application
$matchesFound=@(foreach($entry in $ol.Inspectors){if ($entry.CurrentItem.Subject -eq 'OpsTalX Desktop Lab 20321'){ $entry }})
if($matchesFound.Count -ne 1){throw 'Expected one lab draft'}
$inspector=$matchesFound[0]
$item=$inspector.CurrentItem
if ($item.EntryID -or [int]$item.MeetingStatus -ne 0 -or $item.Body.Trim() -or $item.Class -ne 26){throw 'Not a clean lab draft'}
$codeBase=Get-ItemPropertyValue 'HKCU:\Software\Classes\CLSID\{98A667AA-6CFB-4CC2-80C4-778BFF872F91}\InprocServer32' CodeBase
$assembly=[Reflection.Assembly]::LoadFrom(([uri]$codeBase).LocalPath)
$method=$assembly.GetType('OpsTalX.Planner').GetMethod('CreateLink',[Reflection.BindingFlags]'Static,NonPublic')
$link=$method.Invoke($null,@('{"code":"0000000000"}'))
if($link -cnotmatch '^https://talx\.opslinx\.de/__opstalx_app__/index\.html#calendar=0000000000\.[a-zA-Z0-9_-]{43}$'){throw 'Link format failed'}
if($method.Invoke($null,@('{"code":"123"}')) -or $method.Invoke($null,@('{"code":"0000000000","jwt":"x"}'))){throw 'Invalid response accepted'}
$doc=$inspector.WordEditor
$title='OpsTalX-Konferenz beitreten'
$doc.Range(0,0).InsertBefore($title+[string][char]13+[char]13)
$null=$doc.Hyperlinks.Add($doc.Range(0,$title.Length),$link)
if($doc.Hyperlinks.Count -ne 1 -or $doc.Hyperlinks.Item(1).Address+'#'+$doc.Hyperlinks.Item(1).SubAddress -ne $link -and $doc.Hyperlinks.Item(1).Address -ne $link){throw 'Word hyperlink differs'}
Write-Output 'PASS Outlook WordEditor: exactly one matching lab link, no meeting sent'
