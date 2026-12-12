param([switch]$Test, [string]$Python = 'python', [string]$BuildDirectory)
$ErrorActionPreference = 'Stop'
$nativeRoot = $PSScriptRoot
$repoRoot = Split-Path -Parent $nativeRoot
if (-not $PSBoundParameters.ContainsKey('Python')) {
    $venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
    if (Test-Path $venvPython) {
        $Python = $venvPython
    }
}

function Resolve-VcVars64 {
    if ($env:VCINSTALLDIR) {
        $cand = Join-Path $env:VCINSTALLDIR 'Auxiliary\Build\vcvars64.bat'
        if (Test-Path $cand) { return $cand }
    }
    $vswhereCandidates = @()
    if (${env:ProgramFiles(x86)}) {
        $vswhereCandidates += Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    }
    if ($env:ProgramFiles) {
        $vswhereCandidates += Join-Path $env:ProgramFiles 'Microsoft Visual Studio\Installer\vswhere.exe'
    }
    foreach ($vswhere in $vswhereCandidates) {
        if (-not (Test-Path $vswhere)) { continue }
        $installation = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
        if ($installation) {
            $cand = Join-Path $installation 'VC\Auxiliary\Build\vcvars64.bat'
            if (Test-Path $cand) { return $cand }
        }
    }
    return $null
}

$buildRoot = if ($BuildDirectory) {
    $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDirectory)
} else {
    Join-Path $nativeRoot 'build'
}
New-Item -ItemType Directory -Force -Path $buildRoot | Out-Null
$source = Join-Path $nativeRoot 'collector.cpp'
$output = Join-Path $buildRoot 'elite-native-collector.exe'
$clInPath = Get-Command cl.exe -ErrorAction SilentlyContinue
$hasX64Cl = $clInPath -and ($env:VSCMD_ARG_TGT_ARCH -eq 'x64' -or $clInPath.Source -match '\\x64\\cl\.exe$')
$vcvars = if ($hasX64Cl) { $null } else { Resolve-VcVars64 }
if (-not $hasX64Cl -and -not $vcvars) {
    throw 'Visual Studio C++ x64 Build Tools (or an active x64 cl.exe environment) are required.'
}

Push-Location $buildRoot
try {
    $clArgs = 'cl /nologo /std:c++17 /EHsc /W4 /WX /O2 /MT /guard:cf /DUNICODE /D_UNICODE "{0}" /Fe:"{1}" /link /DYNAMICBASE /NXCOMPAT /guard:cf' -f $source, $output
    if ($vcvars) {
        $buildCommand = 'call "{0}" >nul && {1}' -f $vcvars, $clArgs
    } else {
        $buildCommand = $clArgs
    }
    & $env:ComSpec /d /s /c $buildCommand
    if ($LASTEXITCODE -ne 0) { throw "Native build failed: $LASTEXITCODE" }
    if ($Test) {
        & $Python (Join-Path $nativeRoot 'test_collector.py') --collector $output
        if ($LASTEXITCODE -ne 0) { throw "Native own-process tests failed: $LASTEXITCODE" }
        $formatWork = Join-Path $buildRoot 'format-unit'
        & $Python (Join-Path $nativeRoot 'test_collector_format.py') --source $source --work-dir $formatWork --receipt (Join-Path $buildRoot 'format-unit-receipt.json')
        if ($LASTEXITCODE -ne 0) { throw "Native formatter unit tests failed: $LASTEXITCODE" }
    }
} finally { Pop-Location }
