param([string]$BuildDirectory)
$ErrorActionPreference = 'Stop'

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
        $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
        if ($vs) {
            $cand = Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
            if (Test-Path $cand) { return $cand }
        }
    }
    return $null
}

$build = if ($BuildDirectory) {
    $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDirectory)
} else {
    Join-Path (Split-Path -Parent $PSScriptRoot) 'build\runner'
}
New-Item -ItemType Directory -Path $build -Force | Out-Null
$source = Join-Path $PSScriptRoot 'desktop.cpp'
$output = Join-Path $build 'desktop-helper.exe'
$obj = Join-Path $build 'desktop.obj'
$clInPath = Get-Command cl.exe -ErrorAction SilentlyContinue
$hasX64Cl = $clInPath -and ($env:VSCMD_ARG_TGT_ARCH -eq 'x64' -or $clInPath.Source -match '\\x64\\cl\.exe$')
$vcvars = if ($hasX64Cl) { $null } else { Resolve-VcVars64 }
if (-not $hasX64Cl -and -not $vcvars) {
    throw 'Visual Studio C++ x64 Build Tools (or an active x64 cl.exe environment) are required.'
}

$clArgs = 'cl /nologo /std:c++20 /EHsc /W4 /WX /O2 /MT /guard:cf /utf-8 /DUNICODE /D_UNICODE "{0}" /Fe:"{1}" /Fo:"{2}" /link /DYNAMICBASE /NXCOMPAT /guard:cf ole32.lib oleaut32.lib uiautomationcore.lib user32.lib' -f $source, $output, $obj
$command = if ($vcvars) { 'call "{0}" >nul && {1}' -f $vcvars, $clArgs } else { $clArgs }
& $env:ComSpec /d /s /c $command
if ($LASTEXITCODE -ne 0) { throw "desktop-helper build failed: $LASTEXITCODE" }
