param([Parameter(Mandatory=$true)][string]$Version)
$ErrorActionPreference='Stop'
$wi=New-Object -ComObject WindowsInstaller.Installer
function Read-CalendarRows($db,$sql){
    $view=$db.OpenView($sql)
    $null=$view.Execute()
    while($row=$view.Fetch()){$row.StringData(1)}
    $null=$view.Close()
}
$ids=@()
foreach($name in @("g3-OpsLinX-$Version-install.msi","g3-OpsLinX-Host-$Version-host-install.msi")){
    $file=(Resolve-Path "$PSScriptRoot/../../outputs/$name").Path
    $db=$wi.OpenDatabase($file,0)
    $id=Read-CalendarRows $db "SELECT ComponentId FROM Component WHERE Component='CalendarPart0'"
    if(!$id){throw 'Missing calendar component'}
    $ids+=$id
    $key=Read-CalendarRows $db "SELECT Value FROM Registry WHERE Component_='CalendarRegistration' AND Name='LoadBehavior' AND Root=2"
    if($key -ne '#3'){throw 'Missing automatic loading'}
    $dir=Read-CalendarRows $db "SELECT Directory_Parent FROM Directory WHERE Directory='OpsTalXCalendarDir'"
    if($dir -ne 'ProgramFiles64Folder'){throw 'Unexpected location'}
    $build=Read-CalendarRows $db "SELECT DefaultDir FROM Directory WHERE Directory='OpsTalXCalendarBuild' AND Directory_Parent='OpsTalXCalendarDir'"
    $product=Read-CalendarRows $db "SELECT Value FROM Property WHERE Property='ProductVersion'"
    if(($build -split '\|')[-1] -ne $product){throw 'Wrong calendar version directory'}
    $code=Read-CalendarRows $db "SELECT Value FROM Registry WHERE Component_='CalendarRegistration' AND Name='CodeBase' AND Root=2"
    if($code -ne 'file:///[#CalendarPart0File]'){throw 'Unexpected COM target'}
    foreach($n in 0..4){
        $part=Read-CalendarRows $db "SELECT Component_ FROM FeatureComponents WHERE Feature_='Complete' AND Component_='CalendarPart$n'"
        $binary=Read-CalendarRows $db "SELECT FileName FROM File WHERE Component_='CalendarPart$n'"
        if(!$part -or !$binary){throw 'Missing DLL or feature reference'}
        Write-Output "$name $part $binary"
    }
}
if ($ids.Count -ne 2 -or $ids[0] -ne $ids[1]){throw 'Shared component mismatch'}
Write-Output "PASS automatic Office registration, both MSIs, $($ids[0])"
