param([string]$Destination="$PSScriptRoot\..\msi\calendar")
$ErrorActionPreference='Stop'
$version='1.0.4314.35'
$pkg="$HOME\.nuget\packages\microsoft.web.webview2\$version"
if (!(Test-Path "$pkg\lib\net462\Microsoft.Web.WebView2.Core.dll")) {
    dotnet restore "$PSScriptRoot\WebView.csproj" --packages "$HOME\.nuget\packages"
    if ($LASTEXITCODE) {throw 'WebView2 restore failed'}
}
$lib="$pkg\lib\net462\Microsoft.Web.WebView2"
New-Item -ItemType Directory -Force $Destination | Out-Null
& "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:library /optimize+ /reference:System.Web.Extensions.dll /codepage:65001 "/out:$Destination\OpsTalX.Calendar.dll" "$PSScriptRoot\OfficeInterfaces.cs" "/reference:$lib.Core.dll" "/reference:$lib.WinForms.dll" "$PSScriptRoot\Calendar.cs" "$PSScriptRoot\Planner.cs"
if ($LASTEXITCODE) {throw 'Outlook build failed'}
if ($env:OPSTALX_CALENDAR_SIGNTOOL) {
    $cert='8E84AC698F2E3F7F4ECC11467A456C2AE1C94D74'
    $dll=Join-Path $Destination 'OpsTalX.Calendar.dll'
    & $env:OPSTALX_CALENDAR_SIGNTOOL sign /sha1 $cert /s My /fd SHA256 /tr http://time.certum.pl /td SHA256 $dll
    if ($LASTEXITCODE) {throw 'Calendar signature failed'}
    $sig=Get-AuthenticodeSignature $dll
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Thumbprint -ne $cert -or !$sig.TimeStamperCertificate) {throw 'Calendar signature verification failed'}
}
Copy-Item "$lib.Core.dll","$lib.WinForms.dll","$pkg\runtimes\win-x64\native\WebView2Loader.dll" $Destination -Force
