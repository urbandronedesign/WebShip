<#
.SYNOPSIS
  Clean one PC: list what WebShip left there (old installs, projects, Twinmotion exports, the install itself), then
  delete what you choose. Nothing is deleted before you have seen the list, chosen, and typed DELETE.

.DESCRIPTION
  This file works alone: copy it to the PC, no toolkit needed. It lists, with size and date:

    old        toolkits an update set aside (C:\WebShip-<version>-<date>), unfinished downloads, the plugin and the
               template in an engine WebShip no longer uses
    projects   Unreal projects made from the WebShip template
    exports    Twinmotion exports in <projects folder>\TwinmotionExports
    install    the WebShip in use: toolkit, engine plugin, template, tools, settings (machine.json), Blender add-on.
               Delete it only to start again from nothing, then run Get-WebShip.ps1

  At the question, answer with numbers (1,3-5), with those words, or Enter for nothing.

  Looks in: machine.json's folders, C:\WebShip*, C:\WebShipProjects, every account's Documents\Unreal Projects, and the
  folders given with -Look (two levels deep).

  Listed, but only deleted by number: a project WebShip only imported a scene into (it may be somebody's own), and an old
  toolkit a project is still linked to.
  Never deleted: a git checkout, anything on a network drive (other PCs may use it), the shared data folder
  (C:\WebShipData), Unreal, Twinmotion, Blender, Node.js and the other programs.

  Deleting is final (no Recycle Bin). A folder some program holds is left whole. Links inside a folder are removed,
  never what they point to. Run it as administrator: Program Files and the other accounts' folders need it.
  The last line is WEBSHIP_CLEAN PASS or WEBSHIP_CLEAN FAIL (exit 0 / 1).

.PARAMETER ListOnly  show the list and stop
.PARAMETER Look      more folders to search for projects and toolkits, e.g. -Look D:\Students,E:\Projects
.PARAMETER Select    old, projects, exports, install: choose without the question (still asks for DELETE)
.PARAMETER OlderThanDays  projects and exports only: leave out those changed in the last <n> days
.PARAMETER PathsFile a text file (UTF-8) with one path of the list per line: choose exactly those. One that is not in the list
                     any more stops everything, nothing deleted
.PARAMETER Json      with -ListOnly: also write the list to this file (WebShip-Setup.ps1, the window, reads it)
.PARAMETER Yes       with -Select or -PathsFile: do not ask for DELETE (to clean many PCs by script)

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\Clean-WebShip.ps1
  powershell -ExecutionPolicy Bypass -File .\Clean-WebShip.ps1 -ListOnly -Look D:\Students
  powershell -ExecutionPolicy Bypass -File .\Clean-WebShip.ps1 -Select old
#>
[CmdletBinding()]
param(
    [switch] $ListOnly,
    [string[]] $Look = @(),
    [string[]] $Select = @(),
    [int] $OlderThanDays = 0,
    [string] $PathsFile,
    [string] $Json,
    [switch] $Yes
)
$ErrorActionPreference = "Stop"
trap {
    Write-Host ""
    Write-Host "Clean-WebShip: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "WEBSHIP_CLEAN FAIL"
    exit 1
}
$Groups = @("old", "projects", "exports", "install")
$Select = @($Select | ForEach-Object { "$_" -split "[,; ]+" } | Where-Object { $_ })       # powershell -File passes a,b as one text
$Look = @($Look | ForEach-Object { "$_" -split "[,;]" } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
foreach ($s in $Select) { if ($Groups -notcontains $s) { throw "-Select takes $($Groups -join ', '), not '$s'" } }
if ($Yes -and -not $Select -and -not $PathsFile) { throw "-Yes needs -Select or -PathsFile" }
if ($Select -and $PathsFile) { throw "-Select or -PathsFile, not both" }
if ($Json -and -not $ListOnly) { throw "-Json needs -ListOnly" }
$wanted = @(if ($PathsFile) { Get-Content -LiteralPath $PathsFile -Encoding UTF8 | ForEach-Object { $_.Trim() } | Where-Object { $_ } })
if ($PathsFile -and -not $wanted) { throw "$PathsFile names no path" }

# WEBSHIP_CLEAN_ROOT (tests): this folder stands for the C: drive, and nothing outside it is looked at or deleted.
$Sandbox = if ($env:WEBSHIP_CLEAN_ROOT) { (Get-Item -LiteralPath $env:WEBSHIP_CLEAN_ROOT).FullName.TrimEnd('\') } else { $null }
if ($Sandbox) {
    $Sys = $Sandbox; $PF = "$Sandbox\Program Files"; $PD = "$Sandbox\ProgramData"; $Users = "$Sandbox\Users"
    $MachineFile = "$PD\WebShip\machine.json"
} else {
    $Sys = $env:SystemDrive; $PD = $env:ProgramData; $Users = Split-Path -Parent $env:PUBLIC
    $PF = if ($env:ProgramW6432) { $env:ProgramW6432 } else { $env:ProgramFiles }
    $MachineFile = if ($env:WEBSHIP_MACHINE) { $env:WEBSHIP_MACHINE } else { "$PD\WebShip\machine.json" }
}

# Walks and deletes without ever going through a link (junction, symbolic link), with paths over 260 characters.
Add-Type -TypeDefinition @'
using System; using System.IO; using System.Collections.Generic; using System.Runtime.InteropServices; using System.ComponentModel;
public class WsTree {
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode, Pack = 4)] struct FD { public uint A; public long C, L, W; public uint SH, SL, R0, R1;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string N; [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 14)] public string S; }
  [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)] static extern IntPtr FindFirstFileW(string p, out FD d);
  [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool FindNextFileW(IntPtr h, out FD d);
  [DllImport("kernel32")] static extern bool FindClose(IntPtr h);
  [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool DeleteFileW(string p);
  [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool RemoveDirectoryW(string p);
  [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool SetFileAttributesW(string p, uint a);
  [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool MoveFileW(string a, string b);
  public long Files, Bytes, Newest, Links, Unread; public List<string> Sources = new List<string>(); public List<string> Errors = new List<string>();
  static string X(string p) { return p.StartsWith(@"\\") ? p : @"\\?\" + p; }
  void Err(string p) { if (Errors.Count < 20) Errors.Add(p.Replace(@"\\?\", "") + ": " + new Win32Exception(Marshal.GetLastWin32Error()).Message); }
  void Run(string d, bool del) {
    FD f; var dirs = new List<string>(); IntPtr h = FindFirstFileW(d + @"\*", out f);
    if (h == (IntPtr)(-1)) { Unread++; if (del) Err(d); return; }
    try { do {
      if (f.N == "." || f.N == "..") continue;
      string p = d + @"\" + f.N; bool dir = (f.A & 16) != 0, link = (f.A & 1024) != 0 && (f.R0 == 0xA0000003 || f.R0 == 0xA000000C);
      if (link) { Links++; if (del) { if (!(dir ? RemoveDirectoryW(p) : DeleteFileW(p))) Err(p); } continue; }
      if (dir) { dirs.Add(p); continue; }
      Files++; Bytes += ((long)f.SH << 32) + f.SL; if (f.W > Newest) Newest = f.W;
      string e = Path.GetExtension(f.N).ToLowerInvariant(); if ((e == ".tm" || e == ".blend" || e == ".skp") && Sources.Count < 50) Sources.Add(f.N);
      if (del) { if ((f.A & 1) != 0) SetFileAttributesW(p, 128); if (!DeleteFileW(p)) Err(p); }
    } while (FindNextFileW(h, out f)); } finally { FindClose(h); }
    foreach (var s in dirs) Run(s, del);
    if (del) { SetFileAttributesW(d, 16); if (!RemoveDirectoryW(d)) Err(d); }
  }
  public static WsTree Measure(string p) { var t = new WsTree(); t.Run(X(p), false); return t; }
  public static WsTree Remove(string p) { var t = new WsTree(); t.Run(X(p), true); return t; }
  public static bool Unlink(string p) { return RemoveDirectoryW(X(p)); }
  public static string Rename(string a, string b) { return MoveFileW(X(a), X(b)) ? null : new Win32Exception(Marshal.GetLastWin32Error()).Message; }
}
'@

function Test-Link([string] $p) { $i = Get-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue; return [bool]($i -and $i.LinkType) }
function Get-Dirs([string] $p) {                    # sub-folders, links left out; nothing when it is not there or not readable
    if (-not (Test-Path -LiteralPath $p -PathType Container -ErrorAction SilentlyContinue)) { return }
    Get-ChildItem -LiteralPath $p -Directory -Force -ErrorAction SilentlyContinue | Where-Object { -not $_.LinkType }
}
function Read-Json([string] $f) { try { return Get-Content -LiteralPath $f -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json } catch { return $null } }
function Get-Version([string] $pluginDir) { $j = Read-Json (Join-Path $pluginDir "WebShip.uplugin"); if ($j) { return "$($j.VersionName)" } else { return "?" } }
function Test-Network([string] $p) {
    if ($p.StartsWith("\\")) { return $true }
    try { return ([IO.DriveInfo]::new($p.Substring(0, 1))).DriveType -eq [IO.DriveType]::Network } catch { return $true }
}
function Get-Full([string] $p) { return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($p).TrimEnd('\') }
function Test-Toolkit([string] $p) { return (Test-Path -LiteralPath "$p\Plugins\WebShip\WebShip.uplugin") -and (Test-Path -LiteralPath "$p\Tools\webship.ps1") }

$script:items = New-Object Collections.ArrayList
$script:notes = New-Object Collections.ArrayList
$seen = @{}
function Add-Item([string] $group, [string] $what, [string] $path, [bool] $bulk = $true, [string] $note = "") {
    $path = $path.TrimEnd('\')
    if ($seen[$path.ToLower()] -or -not (Test-Path -LiteralPath $path)) { return }
    $seen[$path.ToLower()] = $true
    if ($path.Length -lt 6 -or ($path -split '\\').Count -lt 2) { return }                      # never a drive
    if ($Sandbox -and -not $path.StartsWith("$Sandbox\", [StringComparison]::OrdinalIgnoreCase)) { return }
    if (Test-Network $path) { [void]$notes.Add("$path is on a network drive: left alone"); return }
    if (Test-Path -LiteralPath "$path\.git") { [void]$notes.Add("$path is a git checkout: never deleted"); return }
    $link = Test-Link $path
    $t = if ($link) { [WsTree]::new() } else { [WsTree]::Measure($path) }
    $say = New-Object Collections.ArrayList
    if ($note) { [void]$say.Add($note) }
    if ($link) { [void]$say.Add("a link: only the link goes") }
    if ($t.Unread -gt 0) { [void]$say.Add("part of it cannot be read: run as administrator") }
    if ($group -eq "projects" -and $t.Sources.Count -gt 0) {
        $more = if ($t.Sources.Count -gt 3) { " ..." } else { "" }
        [void]$say.Add("holds " + (@($t.Sources | Select-Object -First 3) -join ", ") + $more)
    }
    $date = if ($t.Newest) { [DateTime]::FromFileTime($t.Newest) } else { (Get-Item -LiteralPath $path -Force).LastWriteTime }
    [void]$items.Add([pscustomobject]@{ N = 0; Group = $group; What = $what; Path = $path; Bulk = $bulk; Note = ($say -join "; "); Bytes = $t.Bytes; Date = $date; Link = $link })
}
function Format-Size([long] $b) { if ($b -ge 1GB) { return "{0:0.0} GB" -f ($b / 1GB) } elseif ($b -ge 1MB) { return "{0:0} MB" -f ($b / 1MB) } else { return "{0:0} KB" -f [Math]::Ceiling($b / 1KB) } }

# ---------------------------------------------------------------- where to look
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Host "WebShip clean-up of $env:COMPUTERNAME. Looking, nothing is changed yet..."
if (-not $admin -and -not $Sandbox) { Write-Host "Not run as administrator: the other accounts' folders and Program Files may be missing from the list or refuse to go." -ForegroundColor Yellow }
$M = $null
if (Test-Path -LiteralPath $MachineFile) { $M = Read-Json $MachineFile; if (-not $M) { [void]$notes.Add("$MachineFile cannot be read: only the usual folders were searched") } }
$accounts = @(Get-Dirs $Users | Where-Object { @("Public", "Default", "All Users", "Default User") -notcontains $_.Name } | ForEach-Object { $_.FullName })
foreach ($l in $Look) { if (-not (Test-Path -LiteralPath $l)) { throw "-Look ${l}: no such folder" } }
$lookFull = @($Look | ForEach-Object { Get-Full $_ })

$root = if ($M -and $M.webship_root) { "$($M.webship_root)".TrimEnd('\') } elseif (Test-Toolkit "$Sys\WebShip") { "$Sys\WebShip" } else { $null }

# ---------------------------------------------------------------- projects (first: an old toolkit may still be linked to one)
$roots = @($(if ($M) { "$($M.projects_root)" }), "$Sys\WebShipProjects") + $lookFull
foreach ($a in $accounts) {
    $roots += "$a\Documents\Unreal Projects"
    $roots += @(Get-Dirs $a | Where-Object { $_.Name -like "OneDrive*" } | ForEach-Object { "$($_.FullName)\Documents\Unreal Projects" })
}
$linked = @{}                                         # toolkit folder -> the projects linked to it
$found = New-Object Collections.ArrayList
function Find-Projects([string] $dir, [int] $depth) {
    if (Test-Path -Path (Join-Path ([Management.Automation.WildcardPattern]::Escape($dir)) "*.uproject") -PathType Leaf) { [void]$found.Add($dir); return }
    if ($depth -gt 0) { foreach ($d in @(Get-Dirs $dir)) { if (@("TwinmotionExports", "Windows", "System Volume Information") -notcontains $d.Name -and $d.Name -notlike "`$*") { Find-Projects $d.FullName ($depth - 1) } } }
}
$roots = @($roots | Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') -replace '^([A-Za-z]:)$', '$1\' } | Select-Object -Unique)      # "D:" alone would mean D:'s current folder
foreach ($r in $roots) {
    if (Test-Network $r) { [void]$notes.Add("$r is on a network drive: not searched, other PCs may use it"); continue }
    if (Test-Path -LiteralPath $r -PathType Container -ErrorAction SilentlyContinue) { Find-Projects $r 2 }
}
$newer = 0; $sourceOf = @{}
$limit = (Get-Date).AddDays(-$OlderThanDays)
foreach ($p in @($found | Select-Object -Unique)) {
    $pl = Get-Item -LiteralPath "$p\Plugins\WebShip" -Force -ErrorAction SilentlyContinue
    if ($pl -and $pl.LinkType) {
        $to = "$(@($pl.Target)[0])" -replace '\\Plugins\\WebShip\\?$', ''
        if ($to) { $linked[$to.ToLower()] = @($linked[$to.ToLower()]) + (Split-Path -Leaf $p) | Where-Object { $_ } }
    }
    $in = Read-Json "$p\WebShip\intake.json"
    if ($in -and $in.source) { $x = (Split-Path -Parent "$($in.source)").ToLower(); $sourceOf[$x] = @($sourceOf[$x]) + (Split-Path -Leaf $p) | Where-Object { $_ } }
    $before = $items.Count
    if (Test-Path -LiteralPath "$p\WebShip\template.json") { Add-Item "projects" "project" $p }
    elseif ($in -and $in.source) { Add-Item "projects" "project" $p $false "WebShip imported a scene into it, it may be somebody's own: by number only" }
    if ($items.Count -gt $before -and $OlderThanDays -gt 0 -and $items[$before].Date -gt $limit) { $items.RemoveAt($before); $newer++ }
}
foreach ($r in $roots) {
    if (Test-Network $r) { continue }
    foreach ($d in @(Get-Dirs "$r\TwinmotionExports")) {
        $before = $items.Count
        $by = @($sourceOf[$d.FullName.ToLower()] | Where-Object { $_ })
        Add-Item "exports" "Twinmotion export" $d.FullName $true $(if ($by) { "imported into $($by -join ', '); importing it again needs a new export" })
        if ($items.Count -gt $before -and $OlderThanDays -gt 0 -and $items[$before].Date -gt $limit) { $items.RemoveAt($before); $newer++ }
    }
}
if ($newer) { [void]$notes.Add("$newer project(s) or export(s) changed in the last $OlderThanDays days: left out") }

# ---------------------------------------------------------------- toolkits, unfinished downloads
$parents = @("$Sys\", $(if ($root) { Split-Path -Parent $root })) + $lookFull | Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') } | Select-Object -Unique
foreach ($p in $parents) {
    if (Test-Network "$p\") { continue }
    foreach ($d in @(Get-Dirs "$p\" | Where-Object { $_.Name -like "WebShip*" })) {
        $f = $d.FullName
        if ($root -and $f -eq $root) { continue }
        if ($d.Name -match '\.webship-deleting$' -or ($d.Name -match '\.new-[0-9a-f]{6}$' -and ((Test-Toolkit "$f\WebShip") -or -not (Get-ChildItem -LiteralPath $f -Force)))) { Add-Item "old" "unfinished download or clean-up" $f }
        elseif (Test-Toolkit $f) {
            $by = @($linked[$f.ToLower()] | Where-Object { $_ })
            if ($by) { Add-Item "old" "toolkit $(Get-Version "$f\Plugins\WebShip")" $f $false "still used by $($by -join ', '): by number only" }
            else { Add-Item "old" "toolkit $(Get-Version "$f\Plugins\WebShip")" $f }
        }
    }
}
foreach ($r in $roots) { if (-not (Test-Network $r)) { foreach ($d in @(Get-Dirs $r | Where-Object { $_.Name -like "*.webship-deleting" })) { Add-Item "old" "unfinished clean-up" $d.FullName } } }
foreach ($a in $accounts) { foreach ($d in @(Get-Dirs "$a\AppData\Local\Temp" | Where-Object { $_.Name -match '^webship-get-[0-9a-f]{32}$' })) { Add-Item "old" "unfinished download" $d.FullName } }

# ---------------------------------------------------------------- the engines, then the install in use
$engines = @(Get-Dirs "$PF\Epic Games" | Where-Object { $_.Name -like "UE_*" } | ForEach-Object { "$($_.FullName)\Engine" })
$inUse = if ($M -and $M.engine_dir) { "$($M.engine_dir)".TrimEnd('\') } else { $null }
if ($inUse) { $engines = @($inUse) + $engines | Select-Object -Unique }
foreach ($e in $engines) {
    $plug = "$e\Plugins\Marketplace\WebShip"; $tpl = "$(Split-Path -Parent $e)\Templates\TP_WebXR_BP"
    $g = if ($inUse -and $e -ne $inUse) { "old" } else { "install" }
    $ue = Split-Path -Leaf (Split-Path -Parent $e)
    foreach ($d in @(Get-Dirs (Split-Path -Parent $plug)) + @(Get-Dirs (Split-Path -Parent $tpl))) { if ($d -and $d.Name -match '^(WebShip|TP_WebXR_BP)\..*webship-deleting$') { Add-Item "old" "unfinished clean-up" $d.FullName } }
    if (Test-Path -LiteralPath "$plug\WebShip.uplugin") { Add-Item $g "plugin $(Get-Version $plug) in $ue" $plug }
    if (Test-Path -LiteralPath "$tpl\TP_WebXR_BP.uproject") { Add-Item $g "project template in $ue" $tpl }
}
if ($root -and (Test-Path -LiteralPath $root)) {
    if (Test-Toolkit $root) { $by = @($linked[$root.ToLower()] | Where-Object { $_ }); Add-Item "install" "toolkit $(Get-Version "$root\Plugins\WebShip")" $root $true $(if ($by) { "$($by -join ', ') will not find WebShip until it is installed there again" }) }
    else { [void]$notes.Add("$root (webship_root in machine.json) does not look like a WebShip toolkit: left alone") }
}
if (Test-Path -LiteralPath "$PF\WebShip\tools") { Add-Item "install" "tools for every account" "$PF\WebShip\tools" }
foreach ($a in $accounts) {
    Add-Item "install" "tools and certificate of $(Split-Path -Leaf $a)" "$a\AppData\Local\WebShip"
    foreach ($b in @(Get-Dirs "$a\AppData\Roaming\Blender Foundation\Blender")) { Add-Item "install" "Blender $($b.Name) add-on of $(Split-Path -Leaf $a)" "$($b.FullName)\extensions\user_default\webship_export" }
}
foreach ($b in @(Get-Dirs "$PF\Blender Foundation")) { foreach ($v in @(Get-Dirs $b.FullName | Where-Object { $_.Name -match '^\d+\.\d+$' })) { Add-Item "install" "Blender $($v.Name) add-on, every account" "$($v.FullName)\extensions\system\webship_export" } }
if ((Split-Path -Leaf $MachineFile) -eq "machine.json" -and (Split-Path -Leaf (Split-Path -Parent $MachineFile)) -eq "WebShip") { Add-Item "install" "this PC's settings" (Split-Path -Parent $MachineFile) }

# ---------------------------------------------------------------- the list
$title = @{ old = "OLD INSTALLS  (old)"; projects = "PROJECTS  (projects)"; exports = "TWINMOTION EXPORTS  (exports)"; install = "THE WEBSHIP IN USE  (install): only to start again from nothing" }
$n = 0
foreach ($g in $Groups) {
    $of = @($items | Where-Object { $_.Group -eq $g })
    if (-not $of) { continue }
    Write-Host ""
    Write-Host $title[$g] -ForegroundColor Cyan
    foreach ($i in $of) {
        $n++; $i.N = $n
        Write-Host ("{0,4}  {1,8}  {2:yyyy-MM-dd}  {3}: {4}" -f $n, (Format-Size $i.Bytes), $i.Date, $i.What, $i.Path)
        if ($i.Note) { Write-Host ("{0,28}{1}" -f "", $i.Note) -ForegroundColor Yellow }
    }
}
Write-Host ""
foreach ($t in $notes) { Write-Host "Note: $t" -ForegroundColor DarkGray }
if ($Json) {
    $rows = @($items | Where-Object { $_.N } | Sort-Object N | ForEach-Object { [ordered]@{ group = $_.Group; what = $_.What; path = $_.Path; bulk = $_.Bulk; note = $_.Note; bytes = $_.Bytes; date = $_.Date.ToString("yyyy-MM-dd") } })
    [IO.File]::WriteAllText((Get-Full $Json), (ConvertTo-Json -Depth 4 ([ordered]@{ items = $rows; notes = @($notes | ForEach-Object { "$_" }) })))
}
if ($n -eq 0 -and $wanted) { throw "$($wanted[0]) is not in the list any more: nothing deleted" }
if ($n -eq 0) { Write-Host "Nothing of WebShip found."; Write-Host "WEBSHIP_CLEAN PASS nothing to clean"; exit 0 }
Write-Host ("{0} item(s), {1}. Sizes and dates: everything inside, the newest file." -f $n, (Format-Size ($items | Measure-Object Bytes -Sum).Sum))
if ($ListOnly) { Write-Host "WEBSHIP_CLEAN PASS list only, nothing deleted"; exit 0 }

# ---------------------------------------------------------------- the choice
$chosen = @()
if ($Select) { $chosen = @($items | Where-Object { $_.Bulk -and $Select -contains $_.Group }) }
elseif ($wanted) {
    foreach ($w in $wanted) {
        $hit = @($items | Where-Object { $_.Path -eq $w })
        if (-not $hit) { throw "$w is not in the list any more: nothing deleted" }
        $chosen += $hit
    }
}
else {
    Write-Host ""
    $answer = Read-Host "Delete which? Numbers (1,3-5), old, projects, exports, install; Enter = nothing"
    foreach ($w in @("$answer" -split "[,; ]+" | Where-Object { $_ })) {
        if ($Groups -contains $w) { $chosen += @($items | Where-Object { $_.Bulk -and $_.Group -eq $w }) }
        elseif ($w -match '^(\d{1,4})(?:-(\d{1,4}))?$') {
            $from = [int]$Matches[1]; $to = if ($Matches[2]) { [int]$Matches[2] } else { $from }
            if ($from -lt 1 -or $to -gt $n -or $to -lt $from) { throw "'$w' is not in the list (1 to $n): nothing deleted" }
            $chosen += @($items | Where-Object { $_.N -ge $from -and $_.N -le $to })
        }
        else { throw "'$w' not understood: nothing deleted" }
    }
}
$chosen = @($chosen | Sort-Object N -Unique)
if (-not $chosen) { Write-Host "Nothing chosen, nothing deleted."; Write-Host "WEBSHIP_CLEAN PASS nothing deleted"; exit 0 }

Write-Host ""
Write-Host "To delete, for good (no Recycle Bin):" -ForegroundColor Yellow
foreach ($i in $chosen) { Write-Host ("{0,4}  {1,8}  {2}" -f $i.N, (Format-Size $i.Bytes), $i.Path) }
Write-Host ("      {0}" -f (Format-Size ($chosen | Measure-Object Bytes -Sum).Sum))
if (-not $Sandbox) {
    $open = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match '^(UnrealEditor|Twinmotion|blender$)' } | ForEach-Object { $_.ProcessName } | Select-Object -Unique)
    if ($open) { throw "$($open -join ', ') is running: close it (on every account), then run this again. Nothing deleted" }
}
if (-not $Yes) {
    if ((Read-Host "Type DELETE to go on") -cne "DELETE") { Write-Host "Not confirmed, nothing deleted."; Write-Host "WEBSHIP_CLEAN PASS nothing deleted"; exit 0 }
}

# ---------------------------------------------------------------- the deleting
Set-Location -LiteralPath $env:SystemRoot                                  # a folder that is this program's own current one cannot go
[Environment]::CurrentDirectory = $env:SystemRoot
$fails = 0; $freed = 0
foreach ($i in $chosen) {
    $p = $i.Path
    if ($i.Link) { if ([WsTree]::Unlink($p)) { Write-Host "[ OK ] $p (link removed)" -ForegroundColor Green } else { $fails++; Write-Host "[FAIL] ${p}: the link could not be removed" -ForegroundColor Red }; continue }
    # Renamed first: Windows refuses that when a program holds anything inside, so a folder in use stays whole.
    $tmp = if ($p -like "*.webship-deleting") { $p } else { "$p.webship-deleting" }
    if ($tmp -ne $p) {
        if (Test-Path -LiteralPath $tmp) { $tmp = "$p.$([guid]::NewGuid().ToString('N').Substring(0, 6)).webship-deleting" }      # left by a clean-up cut short
        for ($try = 1; $try -le 4; $try++) {                               # a virus scanner lets go after a moment
            $why = [WsTree]::Rename($p, $tmp)
            if (-not $why) { break }
            if ($try -lt 4) { Start-Sleep -Milliseconds 700 }
        }
        if ($why) { $fails++; Write-Host "[FAIL] $p left as it was: $why Close the programs that use it$(if (-not $admin) { ', or run this as administrator' })." -ForegroundColor Red; continue }
    }
    $t = [WsTree]::Remove($tmp)
    if (Test-Path -LiteralPath $tmp) { $fails++; Write-Host "[FAIL] ${p}: part of it is still there, in ${tmp}: $(@($t.Errors)[0])" -ForegroundColor Red }
    else { $freed += $i.Bytes; Write-Host "[ OK ] $p" -ForegroundColor Green }
}
if (@($chosen | Where-Object { $_.Group -eq "install" })) {
    $pfw = "$PF\WebShip"
    if ((Test-Path -LiteralPath $pfw) -and -not (Get-ChildItem -LiteralPath $pfw -Force)) { Remove-Item -LiteralPath $pfw -Force }
    Write-Host "To install WebShip again: Get-WebShip.ps1, from an administrator PowerShell."
}
Write-Host ("{0} deleted, {1} freed{2}" -f ($chosen.Count - $fails), (Format-Size $freed), $(if ($fails) { ", $fails not deleted (see above)" }))
if ($fails) { Write-Host "WEBSHIP_CLEAN FAIL"; exit 1 }
Write-Host "WEBSHIP_CLEAN PASS"
exit 0
