param()
$ErrorActionPreference = 'Stop'
$nativeRoot = $PSScriptRoot
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$installation = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $installation) { throw 'Visual Studio C++ x64 Build Tools are required.' }
$vcvars = Join-Path $installation 'VC\Auxiliary\Build\vcvars64.bat'
$buildRoot = Join-Path $nativeRoot 'build-ui-lifetime'
New-Item -ItemType Directory -Force -Path $buildRoot | Out-Null
$source = Join-Path $nativeRoot 'ui_event_probe.cpp'
$originalFixture = Join-Path $nativeRoot 'ui_event_fixture.asm'
$lifetimeFixture = Join-Path $nativeRoot 'ui_lifetime_fixture.asm'
$output = Join-Path $buildRoot 'elite-ui-event-probe.exe'
Push-Location $buildRoot
try {
    $command = 'call "{0}" >nul && ml64 /nologo /c /Foui_event_fixture.obj "{1}" && ml64 /nologo /c /Foui_lifetime_fixture.obj "{2}" && cl /nologo /std:c++17 /EHsc /W4 /WX /O2 /guard:cf /DUNICODE /D_UNICODE /DELITE_UI_LIFETIME_FIXTURE "{3}" ui_event_fixture.obj ui_lifetime_fixture.obj /Fe:"{4}" /link /DYNAMICBASE /NXCOMPAT /guard:cf' -f $vcvars, $originalFixture, $lifetimeFixture, $source, $output
    & $env:ComSpec /d /s /c $command
    if ($LASTEXITCODE -ne 0) { throw "UI lifetime helper build failed: $LASTEXITCODE" }
} finally { Pop-Location }
