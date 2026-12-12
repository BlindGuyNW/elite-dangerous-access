param([switch]$Test, [string]$Python = 'python', [string]$BuildDirectory)
$ErrorActionPreference = 'Stop'
$nativeRoot = $PSScriptRoot
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$installation = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $installation) { throw 'Visual Studio C++ x64 Build Tools are required.' }
$vcvars = Join-Path $installation 'VC\Auxiliary\Build\vcvars64.bat'
$buildRoot = if ($BuildDirectory) { [IO.Path]::GetFullPath($BuildDirectory) } else { Join-Path $nativeRoot 'build-ui-event-probe' }
New-Item -ItemType Directory -Force -Path $buildRoot | Out-Null
$source = Join-Path $nativeRoot 'ui_event_probe.cpp'
$assembly = Join-Path $nativeRoot 'ui_event_fixture.asm'
$output = Join-Path $buildRoot 'elite-ui-event-probe.exe'
Push-Location $buildRoot
try {
    $buildCommand = 'call "{0}" >nul && ml64 /nologo /c /Foui_event_fixture.obj "{1}" && cl /nologo /std:c++17 /EHsc /W4 /WX /O2 /guard:cf /DUNICODE /D_UNICODE "{2}" ui_event_fixture.obj /Fe:"{3}" /link /DYNAMICBASE /NXCOMPAT /guard:cf' -f $vcvars, $assembly, $source, $output
    & $env:ComSpec /d /s /c $buildCommand
    if ($LASTEXITCODE -ne 0) { throw "UI event probe build failed: $LASTEXITCODE" }
    if ($Test) {
        & $Python -B (Join-Path $nativeRoot 'test_ui_event_probe.py') --probe $output
        if ($LASTEXITCODE -ne 0) { throw "UI event own-fixture tests failed: $LASTEXITCODE" }
    }
} finally { Pop-Location }
