$ErrorActionPreference='Stop'
$s=New-PSSession -ComputerName winlabor2.bi-host.loc -Authentication Kerberos
try {
    $folder=Invoke-Command -Session $s -ScriptBlock {
        if($env:COMPUTERNAME -ne 'WINLABOR2' -or (Get-Process OUTLOOK,olk -ErrorAction Ignore)){throw 'Lab not available'}
        if((Test-Path "$env:LOCALAPPDATA/OpsTalX Outlook Upgrade Lab") -or (Test-Path 'HKCU:/Software/Microsoft/Office/Outlook/Addins/OpsTalX.Calendar')){throw 'Existing user installation'}
        (New-Item -ItemType Directory -Path "$env:TEMP\OpsTalX-Upgrade-$([guid]::NewGuid().ToString('N'))").FullName
    }
    foreach($n in 0..2){Copy-Item "$PSScriptRoot/../msi/calendar/test-$n.msi" -Destination $folder -ToSession $s}
    Invoke-Command -Session $s -ArgumentList $folder -ScriptBlock {
        param($dir)
        $ErrorActionPreference='Stop'
        $base="$env:LOCALAPPDATA\OpsTalX Outlook Upgrade Lab"
        $com='HKCU:\Software\Classes\CLSID\{98A667AA-6CFB-4CC2-80C4-778BFF872F91}\InprocServer32'
        $office='HKCU:\Software\Microsoft\Office\Outlook\Addins\OpsTalX.Calendar'
        $installed=$null
        $held=@()
        try {
            foreach($n in 0..2){
                $msi="$dir\test-$n.msi"
                $exit=(Start-Process msiexec.exe -ArgumentList "/i `"$msi`" /qn /norestart /l*v `"$dir\test-$n.log`"" -Wait -WindowStyle Hidden -PassThru).ExitCode
                if($exit -notin 0,3010){throw "Lab $n failed $exit in $dir"}
                $installed=$msi
                $dest=if($n){"$base\1.0.$n"}else{$base}
                $target=([uri](Get-ItemPropertyValue $com CodeBase)).LocalPath
                if($target -ne "$dest\OpsTalX.Calendar.dll" -or (Get-ItemPropertyValue $office LoadBehavior) -ne 3){throw "Wrong target $target"}
                $sig=Get-AuthenticodeSignature $target
                if($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate){throw 'Signature failed'}
                $probe=@'
$ErrorActionPreference='Stop'
$uri=Get-ItemPropertyValue 'HKCU:\Software\Classes\CLSID\{98A667AA-6CFB-4CC2-80C4-778BFF872F91}\InprocServer32' CodeBase
$module=[Reflection.Assembly]::LoadFrom(([uri]$uri).LocalPath)
$component=$module.CreateInstance('OpsTalX.Calendar')
$xml=[xml]$component.GetCustomUI('Microsoft.Outlook.Appointment')
if($xml.customUI.ribbon.tabs.tab.group.button.label -ne 'OpsTalX-Konferenz'){throw 'Missing calendar command'}
$loaded=[AppDomain]::CurrentDomain.GetAssemblies()|Where-Object {$_.GetName().Name -eq 'OpsTalX.Calendar'}
if(!$loaded){throw 'Calendar not loaded'}
$loaded.Location
'@
                $loadedPath=& "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -STA -Command $probe
                if($LASTEXITCODE -ne 0 -or $loadedPath -ne $target){throw "Wrong CodeBase assembly: $loadedPath"}
                "DLL loaded via lab CodeBase; appointment command returned"
                foreach($handle in $held){if(!$handle.CanRead){throw 'Previous module lost'}}
                "Step $n MSI=$exit locked=$($held.Count) registered=$target"
                foreach($f in Get-ChildItem "$dest\*.dll"){$held+=[IO.File]::Open($f.FullName,'Open','Read','Read')}
            }
        } finally {
            foreach($handle in $held){$handle.Dispose()}
            if($installed){
                $rc=(Start-Process msiexec.exe -ArgumentList "/x `"$installed`" /qn /norestart" -Wait -WindowStyle Hidden -PassThru).ExitCode
                if($rc -notin 0,3010 -or (Test-Path $office)){throw "Lab cleanup $rc"}
                "Lab removed. Machine registration $(Get-ItemPropertyValue 'HKLM:\Software\Microsoft\Office\Outlook\Addins\OpsTalX.Calendar' LoadBehavior)"
            }
        }
    }
} finally {Remove-PSSession $s}
