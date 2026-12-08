param(
    [Parameter(Mandatory)]
    [string] $AppDirectory,
    [string] $MakeNsis = 'makensis.exe'
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$app = (Resolve-Path -LiteralPath $AppDirectory).Path
$versionLine = Select-String -LiteralPath (Join-Path $project 'pubspec.yaml') -Pattern '^version:\s*(\d+\.\d+\.\d+)\+(\d+)\s*$'
if (-not $versionLine) {
    throw 'Expected a numeric version and build number in pubspec.yaml.'
}
$version = $versionLine.Matches[0].Groups[1].Value
$fileVersion = "$version.$($versionLine.Matches[0].Groups[2].Value)"

$requiredFiles = @(
    'venus.exe', 'flutter_windows.dll', 'libmpv-2.dll', 'libEGL.dll',
    'media_kit_video_plugin.dll', 'data\app.so', 'data\icudtl.dat',
    'msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'
)
foreach ($name in $requiredFiles) {
    if (-not (Test-Path -LiteralPath (Join-Path $app $name) -PathType Leaf)) {
        throw "Missing Windows release file: $name"
    }
}

$dist = Join-Path $project 'dist'
$intermediate = Join-Path $project 'build\installer'
New-Item -ItemType Directory -Force -Path $dist, $intermediate | Out-Null
$installer = Join-Path $dist "Venus-$version-windows-x64-setup.exe"
$uninstall = Join-Path $intermediate 'uninstall-files.nsh'

$files = Get-ChildItem -LiteralPath $app -Recurse -File
$directories = Get-ChildItem -LiteralPath $app -Recurse -Directory |
    Sort-Object { $_.FullName.Length } -Descending
$commands = foreach ($entry in @($files) + @($directories)) {
    $path = [IO.Path]::GetRelativePath($app, $entry.FullName).Replace('$', '$$')
    $command = if ($entry.PSIsContainer) { 'RMDir' } else { 'Delete' }
    '{0} "$INSTDIR\{1}"' -f $command, $path
}
Set-Content -LiteralPath $uninstall -Value $commands -Encoding utf8

$arguments = @(
    '/V2', '/INPUTCHARSET', 'UTF8',
    "/DAPP_BUNDLE=$app", "/DAPP_VERSION=$version", "/DFILE_VERSION=$fileVersion",
    "/DUNINSTALL_FILES=$uninstall", "/DOUTPUT_FILE=$installer",
    (Join-Path $PSScriptRoot 'venus.nsi')
)
& $MakeNsis @arguments
if ($LASTEXITCODE -ne 0) {
    throw "NSIS exited with code $LASTEXITCODE."
}
Get-Item -LiteralPath $installer
