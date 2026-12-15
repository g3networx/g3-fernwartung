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
Copy-Item "$lib.Core.dll","$lib.WinForms.dll","$pkg\runtimes\win-x64\native\WebView2Loader.dll" $Destination -Force
