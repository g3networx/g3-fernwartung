$ErrorActionPreference = 'Stop'
$baseline = 'dc4aeef8b0b6bc21f2671150efb96f12952ac2ee'
$native = 'e5efef83e6618a542d3ea9537f18696aa3b71c22ae64ec5e19f48fa488686b06'
$allowed = @(
    '.github/workflows/g3-local-addressbook-build.yml',
    'flutter/test/g3_local_addressbook_test.dart',
    'g3-build/conference-bundle/Build-ConferenceBundle.ps1',
    'g3-build/local-addressbook-release.json',
    'g3-build/package-local-addressbook.py',
    'g3-build/package-password-reliability.py',
    'g3-build/reuse-20161-native.ps1',
    'g3-build/sign-opslinx-packages.ps1',
    'g3-build/verify-local-addressbook-msi.py'
)
$changed = git diff --name-only $baseline HEAD
if ($LASTEXITCODE -or !$changed -or ($changed | Where-Object { $_ -cnotin $allowed })) {
    throw 'The native source has changed since build 20161 was compiled.'
}
$release = Get-Content g3-build/local-addressbook-release.json -Raw | ConvertFrom-Json
if ($release.version -cnotin @('1.5.3-g3.70.20161', '1.5.3-g3.70.20233')) {
    throw 'The verified 20161 native runtime is not approved for this package version.'
}

$archive = Join-Path $env:RUNNER_TEMP 'native-20161.zip'
$headers = @{Authorization="Bearer $env:GH_TOKEN"; Accept='application/vnd.github+json'}
$acceptedRelease = $release.version -eq '1.5.3-g3.70.20233'
$artifactId, $archiveDigest = if ($acceptedRelease) {
    '15002665006', '77755049a7667a98e10bb1209293b3a2949344baa849ed2068153ea0795ec08b'
} else {
    '15001547540', '22488aef7684c0624844d1fd586c1a4c90946488db45d68e61e5d92cce65cc7e'
}
Invoke-WebRequest "https://api.github.com/repos/g3networx/g3-fernwartung/actions/artifacts/$artifactId/zip" -Headers $headers -OutFile $archive
if ((Get-FileHash -LiteralPath $archive).Hash -ine $archiveDigest) {
    throw 'The approved native artifact digest changed.'
}
$stage = Join-Path $env:RUNNER_TEMP 'approved-native-20161'
Expand-Archive -LiteralPath $archive -DestinationPath $stage
$payloadName = if ($acceptedRelease) {'g361-runtime-payload.zip'} else {'upn-native-candidate.zip'}
$payload = @(Get-ChildItem $stage -Filter $payloadName -File -Recurse)
if ($payload.Count -ne 1) { throw 'The approved native artifact has an unexpected layout.' }
$runtime = Join-Path $stage 'runtime'
Expand-Archive -LiteralPath $payload[0].FullName -DestinationPath $runtime
$prior = if ($acceptedRelease) {
    $record = Get-Content (Join-Path $stage 'g361-release-provenance.json') -Raw | ConvertFrom-Json
    if ($record.source_commit -ne '3a86ca98ee46819649740b51434cd1cb8ccbbcc5' -or
        $record.version -ne '1.5.3-g3.70.20161' -or $record.native_source_commit -ne $baseline -or
        $record.native_reuse_run -ne '45562171803' -or $record.native_sha256 -ne $native) {
        throw 'The previously accepted 20161 release provenance differs.'
    }
    @{
        source_commit=$record.native_source_commit; native_sha256=$record.native_sha256
        native_rebuilt=$true; run_id=$record.native_reuse_run
        windows_logon_parser_tests_passed=$record.windows_logon_parser_tests_passed
    }
} else {
    Get-Content (Join-Path $runtime 'upn-core-provenance.json') -Raw | ConvertFrom-Json
}
if ($prior.source_commit -ne $baseline -or $prior.native_sha256 -ne $native -or !$prior.native_rebuilt -or $prior.run_id -ne '45562171803') {
    throw 'The approved native artifact provenance differs.'
}
if ((Get-FileHash -LiteralPath (Join-Path $runtime 'librustdesk.dll')).Hash -ine $native -or
    (Get-FileHash -LiteralPath (Join-Path $runtime 'dylib_virtual_display.dll')).Hash -ine 'f9d8b701177e708e64effe79ffe669ff04a04eb15456983ec7f44d98c79d26c9') {
    throw 'A native runtime payload differs from the verified candidate.'
}
New-Item -ItemType Directory -Force target/release/deps,outputs | Out-Null
if ($acceptedRelease) {
    $hostLauncher = Join-Path $stage 'g3Host.exe'
    if ((Get-FileHash -LiteralPath $hostLauncher).Hash -ine '32b98ed09a141e92ac2f2d602401c5e417a1511c7f494824424fe90ff78c03d0') {
        throw 'The accepted Host launcher digest differs.'
    }
    Copy-Item -LiteralPath $hostLauncher -Destination outputs/
}
Copy-Item -LiteralPath (Join-Path $runtime 'librustdesk.dll') -Destination target/release/
Copy-Item -LiteralPath (Join-Path $runtime 'dylib_virtual_display.dll') -Destination target/release/deps/
@{
    source_commit=$env:GITHUB_SHA; native_sha256=$native; native_rebuilt=$false
    native_source_commit=$baseline; native_reuse_run=$prior.run_id
    windows_logon_parser_tests_passed=$prior.windows_logon_parser_tests_passed; run_id=$env:GITHUB_RUN_ID
} | ConvertTo-Json | Set-Content outputs/upn-core-provenance.json

$environment = Get-Content g3-build/build.ps1 -Raw
$boundary = $environment.IndexOf('git clone https://github.com/microsoft/vcpkg.git')
if ($boundary -lt 0) { throw 'Could not locate the native build setup boundary.' }
$setup = $environment.Substring(0,$boundary).Replace('$source=(Resolve-Path "$PSScriptRoot/..").Path','$source=(Get-Location).Path')
$setup = $setup.Replace('$PSScriptRoot','$source/g3-build')
$env:G3_BUILD_VERSION = '1.5.0-g3.40'
& ([scriptblock]::Create($setup))
"$env:RUNNER_TEMP/g3-tools/flutter/bin" | Out-File $env:GITHUB_PATH -Append -Encoding utf8
