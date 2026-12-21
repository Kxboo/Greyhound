# Greyhound update / roll back: the swap (2026-12-13). Started by plugins\greyhound-updater\updater.py from a COPY in %TEMP%
# (the Greyhound folder is renamed here, so nothing may run from inside it). Windows PowerShell 5.1.
#   1. closes Greyhound (as its own X button would) and waits until nothing runs from its folder (Greyhound's plug-in servers are stopped;
#      anything else is named and waited for)
#   2. <old> -> <park> (the previous version), <incoming> -> <old> (same path: shortcuts keep working)
#   3. the user's own files (plan.carry: what the old release did not ship) move from <park> into <old>; a path the new build has is kept
#   4. (update, 2026-12-14, the user: "the older version should no longer exist after an update") the old build is REMOVED: first the
#      user's own files the new build also ships (step 3 kept the new one) move into <old>\kept_from_old_version\, so nothing of theirs
#      is lost; a file that cannot be deleted is named for the user. Then a result for the card, the new Greyhound starts
# Any failure in 2-3 puts everything back where it was.
param([Parameter(Mandatory = $true)][string]$Plan)
$ErrorActionPreference = 'Stop'
$p = Get-Content -Raw -LiteralPath $Plan | ConvertFrom-Json
$old = [IO.Path]::GetFullPath($p.old)
$incoming = [IO.Path]::GetFullPath($p.incoming)
$park = [IO.Path]::GetFullPath($p.park)
$older = $park + '.older'
$interactive = [bool]$p.start
Write-Host ''
Write-Host ('  Greyhound ' + $p.mode + ':  ' + $p.label_from + '  ->  ' + $p.label_to)
Write-Host ('  folder: ' + $old)
Write-Host ''

function Get-FromFolder {
    $pre = $old.TrimEnd('\') + '\'
    @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($pre, [StringComparison]::OrdinalIgnoreCase) -and $_.ProcessId -ne $PID })
}

# 1. close Greyhound, wait for its folder to be free
foreach ($g in @(Get-Process -Name Greyhound -ErrorAction SilentlyContinue)) {
    if ($g.Path -and $g.Path.StartsWith($old.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
        Write-Host '  closing Greyhound ...'
        [void]$g.CloseMainWindow()
    }
}
$deadline = (Get-Date).AddSeconds(45)
while ((Get-FromFolder).Count -gt 0 -and (Get-Date) -lt $deadline) {
    foreach ($s in (Get-FromFolder)) {          # a plug-in's background server (<plug-in>\x.py serve / serve --no-browser, e.g. on 127.0.0.1:8770): stopped, it starts again with Greyhound
        if ($s.ProcessId -ne [int]$p.pid -and $s.CommandLine -match '\\plugins\\[^"]+\.py"?\s+serve\b') { Stop-Process -Id $s.ProcessId -Force -ErrorAction SilentlyContinue }
    }
    Start-Sleep -Milliseconds 500
}
while ((Get-FromFolder).Count -gt 0) {
    Write-Host '  still running from the Greyhound folder (nothing was changed yet):'
    foreach ($s in (Get-FromFolder)) { Write-Host ('     ' + $s.Name + '  (process ' + $s.ProcessId + ')') }
    if (-not $interactive) { throw 'programs still run from the Greyhound folder' }
    $a = Read-Host '  Close them, then press Enter (or type cancel)'
    if ($a -eq 'cancel') { Write-Host '  Cancelled: nothing was changed.'; exit 1 }
}

# 2 + 3. swap and carry, everything put back on failure
$moved = @()
$step = ''
try {
    if (Test-Path -LiteralPath $park) {
        $step = 'set the version before aside'
        Rename-Item -LiteralPath $park -NewName (Split-Path $older -Leaf)
    }
    $step = 'park this Greyhound'
    Rename-Item -LiteralPath $old -NewName (Split-Path $park -Leaf)
    $step = 'put the new Greyhound in its place'
    Move-Item -LiteralPath $incoming -Destination $old
    $step = 'move your own files over'
    $kept = 0
    foreach ($rel in @($p.carry)) {
        $src = Join-Path $park $rel
        $dst = Join-Path $old $rel
        if (-not (Test-Path -LiteralPath $src)) { continue }
        if (Test-Path -LiteralPath $dst) { $kept++; continue }          # the new build ships this path itself
        $dir = Split-Path $dst -Parent
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        Move-Item -LiteralPath $src -Destination $dst
        $moved += $rel
    }
    Write-Host ('  moved over: ' + $moved.Count + ' of your own files / folders' + $(if ($kept) { ' (' + $kept + ' the new build has itself: kept the new one)' } else { '' }))
} catch {
    $err = $_.Exception.Message
    Write-Host ('  !! FAILED to ' + $step + ': ' + $err)
    Write-Host '  putting everything back ...'
    try {
        foreach ($rel in $moved) { Move-Item -LiteralPath (Join-Path $old $rel) -Destination (Join-Path $park $rel) -ErrorAction SilentlyContinue }
        if ((Test-Path -LiteralPath $old) -and (Test-Path -LiteralPath $park)) { Move-Item -LiteralPath $old -Destination $incoming }
        if (Test-Path -LiteralPath $park) { Rename-Item -LiteralPath $park -NewName (Split-Path $old -Leaf) }
        if (Test-Path -LiteralPath $older) { Rename-Item -LiteralPath $older -NewName (Split-Path $park -Leaf) }
        Write-Host '  Everything is back as it was. Greyhound was NOT updated.'
    } catch {
        Write-Host ('  !! could not put everything back: ' + $_.Exception.Message)
        Write-Host ('     Your Greyhound is in: ' + $park + '   (rename it back to ' + (Split-Path $old -Leaf) + ')')
    }
    if ($interactive) { Read-Host '  Press Enter to close' | Out-Null }
    exit 2
}

# 4. tidy up, result, start
if ($p.mode -eq 'rollback' -and $p.park_final) {
    Rename-Item -LiteralPath $park -NewName (Split-Path ([string]$p.park_final) -Leaf)          # the version rolled back from is the previous one now
    $park = [IO.Path]::GetFullPath($p.park_final)
}
if ($p.stage -and (Test-Path -LiteralPath $p.stage)) { Remove-Item -LiteralPath $p.stage -Recurse -Force -ErrorAction SilentlyContinue }
$keptDir = ''
$removed = $false
if ($p.mode -eq 'update') {
    $keptRel = @()
    foreach ($rel in @($p.carry)) { if ((Test-Path -LiteralPath (Join-Path $park $rel)) -and -not ($moved -contains $rel)) { $keptRel += $rel } }
    if ($keptRel.Count) {
        $keptDir = Join-Path $old 'kept_from_old_version'
        foreach ($rel in $keptRel) {
            $dst = Join-Path $keptDir $rel
            New-Item -ItemType Directory -Path (Split-Path $dst -Parent) -Force | Out-Null
            Move-Item -LiteralPath (Join-Path $park $rel) -Destination $dst -Force
        }
        Write-Host ('  ' + $keptRel.Count + ' of your files the new build also has: your copies are in ' + $keptDir)
    }
    for ($i = 0; $i -lt 5 -and (Test-Path -LiteralPath $park); $i++) {
        try { Remove-Item -LiteralPath $park -Recurse -Force -ErrorAction Stop } catch { Start-Sleep -Seconds 2 }
    }
    if (Test-Path -LiteralPath $park) { Write-Host ('  !! the old version could not be removed completely (a file in it is in use): delete this folder in Explorer: ' + $park) }
    else { $removed = $true }
}
if (Test-Path -LiteralPath $older) { Remove-Item -LiteralPath $older -Recurse -Force -ErrorAction SilentlyContinue }          # the version before the previous one
$res = Join-Path $old 'plugins\greyhound-updater\plugin_data'
New-Item -ItemType Directory -Path $res -Force | Out-Null
$out = [ordered]@{ mode = $p.mode; from = $p.label_from; to = $p.label_to; at = (Get-Date).ToString('s'); previous = $(if ($removed) { '' } else { $park }); removed = $removed; kept_from_old_version = $keptDir; moved = $moved.Count }
($out | ConvertTo-Json) | Set-Content -LiteralPath (Join-Path $res 'update_result.json') -Encoding UTF8
Write-Host ('  done: ' + $p.label_to + ' is in ' + $old)
if ($removed) { Write-Host '  the old version is removed' } elseif ($p.mode -ne 'update') { Write-Host ('  the version before is kept in: ' + $park) }
if ($p.start) {
    Start-Process -FilePath (Join-Path $old 'Greyhound.exe') -WorkingDirectory $old
    Start-Sleep -Seconds 2
}
exit 0
