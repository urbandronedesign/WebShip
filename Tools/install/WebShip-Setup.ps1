<#
.SYNOPSIS
  The WebShip Setup window: clean this PC of old installs and projects, then install or update WebShip.
  Start it with WebShip-Setup.cmd (double-click), which asks for administrator rights.

.DESCRIPTION
  Only a window. The work is done by the two scripts beside it, so their rules hold here too:
    Clean-WebShip.ps1   finds what is on the PC (-ListOnly -Json) and deletes the ticked paths (-PathsFile -Yes)
    Get-WebShip.ps1     downloads the latest release, checks it and runs the installer
  Old installs are ticked at the start; projects, exports and the WebShip in use never are.

.PARAMETER TestPlan  tests only: a JSON file that ticks, answers and starts, with the window off the screen
                     { "tick": ["part of a path"], "install": true, "answer": true, "out": "<folder>" }
#>
[CmdletBinding()]
param([string] $TestPlan)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms
trap {
    if ($TestPlan) { Write-Host "WebShip Setup: $($_.Exception.Message) $($_.InvocationInfo.PositionMessage)" }
    else { [void][Windows.MessageBox]::Show("WebShip Setup stopped: $($_.Exception.Message)", "WebShip Setup", "OK", "Error") }
    exit 1
}
$Clean = Join-Path $PSScriptRoot "Clean-WebShip.ps1"
$Get = Join-Path $PSScriptRoot "Get-WebShip.ps1"
foreach ($f in $Clean, $Get) { if (-not (Test-Path -LiteralPath $f)) { throw "$(Split-Path -Leaf $f) is missing beside WebShip-Setup.ps1" } }
$Plan = if ($TestPlan) { Get-Content -LiteralPath $TestPlan -Raw -Encoding UTF8 | ConvertFrom-Json } else { $null }
$Work = Join-Path ([IO.Path]::GetTempPath()) ("webship-window-" + [guid]::NewGuid().ToString("N"))
[void](New-Item -ItemType Directory $Work)

[xml] $xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="WebShip Setup" Width="920" Height="700" MinWidth="720" MinHeight="520" WindowStartupLocation="CenterScreen"
        FontFamily="Segoe UI" FontSize="14" Background="#F5F6F8" Foreground="#1B1F24">
  <Window.Resources>
    <Style TargetType="Button">
      <Setter Property="Padding" Value="14,7"/><Setter Property="Margin" Value="8,0,0,0"/><Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#B9C0C9"/>
    </Style>
  </Window.Resources>
  <DockPanel Margin="24,18,24,18">
    <StackPanel DockPanel.Dock="Top" Margin="0,0,0,12">
      <TextBlock x:Name="Head" FontSize="24" FontWeight="SemiBold"/>
      <TextBlock x:Name="Sub" TextWrapping="Wrap" Foreground="#4A5460" Margin="0,4,0,0"/>
    </StackPanel>
    <DockPanel DockPanel.Dock="Bottom" Margin="0,14,0,0" LastChildFill="True">
      <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
        <Button x:Name="Copy" Content="Copy the text"/>
        <Button x:Name="Back" Content="Back to the list"/>
        <Button x:Name="Folder" Content="Search another folder..."/>
        <Button x:Name="Go" FontWeight="SemiBold" Background="#1F5FBF" Foreground="White" BorderBrush="#1F5FBF" IsDefault="True"/>
      </StackPanel>
      <StackPanel VerticalAlignment="Center">
        <TextBlock x:Name="Status" TextTrimming="CharacterEllipsis" Foreground="#4A5460"/>
        <ProgressBar x:Name="Bar" Height="4" IsIndeterminate="True" Margin="0,6,0,0"/>
      </StackPanel>
    </DockPanel>
    <Border x:Name="InstallBox" DockPanel.Dock="Bottom" Background="White" BorderBrush="#D9DDE3" BorderThickness="1" CornerRadius="4" Padding="14,10" Margin="0,12,0,0">
      <CheckBox x:Name="Install" IsChecked="True" VerticalContentAlignment="Top">
        <StackPanel Margin="4,-2,0,0">
          <TextBlock FontWeight="SemiBold" Text="Install or update WebShip"/>
          <TextBlock TextWrapping="Wrap" Foreground="#4A5460" Text="The latest version, with Blender and the other tools it needs. If Unreal 5.9 or Twinmotion 2027.1 is missing, the Epic Games Launcher opens for you to install it."/>
        </StackPanel>
      </CheckBox>
    </Border>
    <Border Background="White" BorderBrush="#D9DDE3" BorderThickness="1" CornerRadius="4">
      <Grid>
        <ScrollViewer x:Name="ListPage" VerticalScrollBarVisibility="Auto"><StackPanel x:Name="List" Margin="14,8,14,12"/></ScrollViewer>
        <DockPanel x:Name="RunPage" Visibility="Collapsed">
          <ScrollViewer x:Name="TodoBox" DockPanel.Dock="Top" MaxHeight="190" VerticalScrollBarVisibility="Auto" Background="#FFF8E6">
            <StackPanel x:Name="Todo" Margin="14,8,14,10"/>
          </ScrollViewer>
          <TextBox x:Name="Log" IsReadOnly="True" TextWrapping="Wrap" VerticalScrollBarVisibility="Auto" BorderThickness="0" Padding="10"
                   FontFamily="Consolas" FontSize="12.5"/>
        </DockPanel>
      </Grid>
    </Border>
  </DockPanel>
</Window>
'@
$W = [Windows.Markup.XamlReader]::Load((New-Object Xml.XmlNodeReader $xaml))
$ui = @{}
foreach ($n in "Head", "Sub", "Copy", "Back", "Folder", "Go", "Status", "Bar", "InstallBox", "Install", "ListPage", "List", "RunPage", "TodoBox", "Todo", "Log") { $ui[$n] = $W.FindName($n) }

$script:look = @(); $script:rows = @(); $script:job = $null; $script:asked = @(); $script:problems = @(); $script:headline = ""
$Groups = [ordered]@{
    old      = @("Old WebShip installs", "Earlier versions and unfinished downloads. Safe to remove.")
    projects = @("Projects", "Unreal projects made with WebShip. Copy the work you want to keep first.")
    exports  = @("Twinmotion exports", "Files made while importing a scene. The Twinmotion scene itself is not touched.")
    install  = @("The WebShip in use", "Only to start again from nothing.")
}

function Show-On([string[]] $names) { foreach ($n in "Copy", "Back", "Folder", "Go", "Bar", "InstallBox", "ListPage", "RunPage", "TodoBox") { $ui[$n].Visibility = if ($names -contains $n) { "Visible" } else { "Collapsed" } } }
function Format-Size([double] $b) { if ($b -ge 1GB) { "{0:0.0} GB" -f ($b / 1GB) } elseif ($b -ge 1MB) { "{0:0} MB" -f ($b / 1MB) } else { "{0:0} KB" -f [Math]::Ceiling($b / 1KB) } }
function Ask([string] $text, [string] $buttons, [string] $icon) {        # $true for Yes / OK; the safe answer is the default one
    $script:asked += $text
    if ($Plan) { return [bool]$Plan.answer }
    $default = if ($buttons -eq "YesNo") { "No" } else { "Cancel" }
    return @("Yes", "OK") -contains "$([Windows.MessageBox]::Show($W, $text, 'WebShip Setup', $buttons, $icon, $default))"
}
function New-Text([string] $text, [string] $color = "#1B1F24", [double] $size = 14, [string] $weight = "Normal") {
    $t = New-Object Windows.Controls.TextBlock
    $t.Text = $text; $t.TextWrapping = "Wrap"; $t.Foreground = $color; $t.FontSize = $size; $t.FontWeight = $weight
    return $t
}

# ---------------------------------------------------------------- the scripts, run hidden; their text is read as it comes
function Quote([string] $s) { return "'" + $s.Replace("'", "''") + "'" }
function Start-Job2([string] $kind, [string] $command, [scriptblock] $done) {
    $out = Join-Path $Work ("{0}-{1}.log" -f $kind, [guid]::NewGuid().ToString("N").Substring(0, 6))
    # To a file, not a pipe: a program the installer leaves open (the Epic launcher) would keep a pipe open for ever.
    $cmd = "[Console]::OutputEncoding = New-Object Text.UTF8Encoding `$false; & $command; exit `$LASTEXITCODE"
    $p = Start-Process powershell.exe -WindowStyle Hidden -PassThru -ArgumentList "-NoProfile -ExecutionPolicy Bypass -Command `"$cmd`"" -RedirectStandardOutput $out -RedirectStandardError "$out.err"
    $null = $p.Handle
    $script:job = @{ Kind = $kind; Proc = $p; Out = $out; Pos = 0L; Dec = (New-Object Text.UTF8Encoding $false).GetDecoder(); Rest = ""; Lines = (New-Object Collections.Generic.List[string]); Done = $done }
    $timer.Start()
}
function Read-Job {
    $j = $script:job
    $fs = New-Object IO.FileStream($j.Out, [IO.FileMode]::Open, [IO.FileAccess]::Read, ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
    try {
        [void]$fs.Seek($j.Pos, "Begin")
        $buf = New-Object byte[] 65536
        $text = New-Object Text.StringBuilder
        while (($n = $fs.Read($buf, 0, $buf.Length)) -gt 0) {
            $j.Pos += $n
            $chars = New-Object char[] ($j.Dec.GetCharCount($buf, 0, $n))
            $c = $j.Dec.GetChars($buf, 0, $n, $chars, 0)
            [void]$text.Append($chars, 0, $c)
        }
    } finally { $fs.Dispose() }
    $parts = ($j.Rest + $text.ToString()) -split "`n"
    $j.Rest = $parts[-1]
    if ($parts.Count -gt 1) { Add-Lines $parts[0..($parts.Count - 2)] }
}
function Add-Lines([string[]] $lines) {
    $j = $script:job; $new = New-Object Text.StringBuilder
    foreach ($l in $lines) {
        $l = @($l.TrimEnd("`r") -split "`r")[-1].TrimEnd()
        if ($l -match '[\u2588\u2592]' -or $l -match '^\s*[-\\|/]\s*$') { continue }          # winget's progress bars
        $j.Lines.Add($l)
        if ($j.Kind -eq "scan") { continue }
        [void]$new.AppendLine($l)
        if ($l -match '^== (?:\d+\w?\s+)?(.+)$') { $ui.Status.Text = $Matches[1] }
        elseif ($l -match '^\s+(downloading|installing|unpacking|upgrading|running)\b') { $ui.Status.Text = $l.Trim() }
        elseif ($l -match '^\s+waiting up to \d+ min for the Launcher') {
            $ui.Head.Text = "Your turn: the Epic Games Launcher"
            $ui.Sub.Text = "Sign in, then install what is missing: Unreal Engine 5.9 (Unreal Engine > Library > +) and Twinmotion 2027.1. Leave this window open, it goes on by itself."
            $ui.Status.Text = "Waiting for the Epic Games Launcher (up to 4 hours)"
        }
        if ($l -match '^\[(FAIL|TODO)\] (.+)$') { $script:problems += @{ Kind = $Matches[1]; Text = $Matches[2] } }
        elseif ($l -match '^(?:Clean-WebShip|Get-WebShip|WebShip install): (.+)$') { $script:problems += @{ Kind = "FAIL"; Text = $Matches[1] } }
    }
    if ($new.Length) { $ui.Log.AppendText($new.ToString()); $ui.Log.ScrollToEnd() }
}
$timer = New-Object Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromMilliseconds(250)
$timer.Add_Tick({
    try {
        $over = $script:job.Proc.HasExited                       # asked before the last read, or its last lines could be missed
        Read-Job
        if (-not $over) { return }
        $timer.Stop()
        $j = $script:job
        if ($j.Rest) { $r = $j.Rest; $j.Rest = ""; Add-Lines @($r) }
        $err = @(Get-Content -LiteralPath "$($j.Out).err" -ErrorAction SilentlyContinue | Where-Object { $_.Trim() })
        if ($err) { Add-Lines $err }
        $script:job = $null
        & $j.Done $j
    } catch { $timer.Stop(); $script:job = $null; Show-End $false "WebShip Setup stopped" $_.Exception.Message }
})

# ---------------------------------------------------------------- the list
function Start-Scan {
    $ui.Head.Text = "WebShip Setup"
    $ui.Sub.Text = "Looking for WebShip on $env:COMPUTERNAME. Nothing is changed."
    $ui.Status.Text = "Measuring folders, this can take a minute"
    $ui.List.Children.Clear()
    Show-On "ListPage", "Bar"
    $script:json = Join-Path $Work "list.json"
    Remove-Item -LiteralPath $script:json -Force -ErrorAction SilentlyContinue
    $cmd = "$(Quote $Clean) -ListOnly -Json $(Quote $script:json)"
    if ($script:look) { $cmd += " -Look " + (@($script:look | ForEach-Object { Quote $_ }) -join ",") }
    Start-Job2 "scan" $cmd {
        param($j)
        if (Test-Path -LiteralPath $script:json) { Show-List (Get-Content -LiteralPath $script:json -Raw -Encoding UTF8 | ConvertFrom-Json) }
        else { $script:look = @(); $ui.Log.Text = $j.Lines -join "`r`n"; Show-End $false "The search did not work" (@($j.Lines | Where-Object { $_ -like "Clean-WebShip: *" }) + "See the text below.")[0] }
    }
}
function Show-List($data) {
    $script:rows = @()
    foreach ($g in $Groups.Keys) {
        $of = @($data.items | Where-Object { $_.group -eq $g })
        if (-not $of) { continue }
        $t = New-Text $Groups[$g][0] "#1B1F24" 16 "SemiBold"; $t.Margin = "0,10,0,0"; [void]$ui.List.Children.Add($t)
        $t = New-Text $Groups[$g][1] "#4A5460" 13; $t.Margin = "0,0,0,4"; [void]$ui.List.Children.Add($t)
        foreach ($i in $of) {
            $s = New-Object Windows.Controls.StackPanel; $s.Margin = "4,-2,0,0"
            $title = $i.what.Substring(0, 1).ToUpper() + $i.what.Substring(1)
            if ($g -eq "projects") { $title = Split-Path -Leaf $i.path }
            [void]$s.Children.Add((New-Text ("{0}   {1}, last changed {2}" -f $title, (Format-Size $i.bytes), $i.date)))
            [void]$s.Children.Add((New-Text $i.path "#4A5460" 12.5))
            if ($i.note) { [void]$s.Children.Add((New-Text (($i.note -replace ',? ?:? by number only', '')) "#8A5300" 12.5)) }
            $c = New-Object Windows.Controls.CheckBox
            $c.Content = $s; $c.Margin = "0,5,0,3"; $c.VerticalContentAlignment = "Top"
            $c.IsChecked = ($g -eq "old" -and $i.bulk)
            [Windows.Automation.AutomationProperties]::SetName($c, "$title, $($i.path)")
            $c.Add_Click({ Update-Go })
            [void]$ui.List.Children.Add($c)
            $script:rows += [pscustomobject]@{ Box = $c; Item = $i; Title = $title }
        }
    }
    if (-not $script:rows) { [void]$ui.List.Children.Add((New-Text "Nothing of WebShip found on this PC: there is nothing to remove." "#4A5460")) }
    foreach ($n in @($data.notes)) { $t = New-Text $n "#4A5460" 12.5; $t.Margin = "0,8,0,0"; [void]$ui.List.Children.Add($t) }
    $ui.Sub.Text = "Tick what to remove from $env:COMPUTERNAME, then press the blue button. Old installs are ticked already."
    Show-On "ListPage", "InstallBox", "Folder", "Go"
    $ui.ListPage.ScrollToTop()
    Update-Go
    if ($Plan) { [void]$W.Dispatcher.BeginInvoke([Windows.Threading.DispatcherPriority]::Background, [Action] { Invoke-Plan }) }
}
function Get-Ticked { return @($script:rows | Where-Object { $_.Box.IsChecked }) }
function Update-Go {
    $n = @(Get-Ticked).Count; $bytes = (@(Get-Ticked | ForEach-Object { $_.Item.bytes }) | Measure-Object -Sum).Sum
    $what = "$n item" + $(if ($n -ne 1) { "s" })
    $ui.Go.Content = if ($n -and $ui.Install.IsChecked) { "Remove $what and install" } elseif ($n) { "Remove $what" } else { "Install or update" }
    $ui.Go.IsEnabled = [bool]($n -or $ui.Install.IsChecked)
    $ui.Status.Text = if ($n) { "$(Format-Size $bytes) to remove" } else { "Nothing to remove" }
}

# ---------------------------------------------------------------- the work
function Start-Work {
    $ticked = @(Get-Ticked); $script:install = [bool]$ui.Install.IsChecked
    if (-not $ticked -and -not $script:install) { return }
    while (-not $env:WEBSHIP_CLEAN_ROOT) {
        $open = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match '^(UnrealEditor|Twinmotion|blender$)' } | ForEach-Object { $_.ProcessName -replace '-.*', '' } | Select-Object -Unique)
        if (-not $open) { break }
        if (-not (Ask "Save and close first, on every account of this PC: $($open -join ', ').`n`nPress OK when they are closed." "OKCancel" "Warning")) { return }
    }
    if ($ticked) {
        $names = @($ticked | Select-Object -First 12 | ForEach-Object { "-  $($_.Title)  ($(Format-Size $_.Item.bytes))" })
        if ($ticked.Count -gt 12) { $names += "-  and $($ticked.Count - 12) more" }
        $text = "Remove for good? There is no Recycle Bin.`n`n" + ($names -join "`n")
        $p = @($ticked | Where-Object { $_.Item.group -eq "projects" }).Count
        if ($p) { $text += "`n`nThis includes $p project$(if ($p -ne 1) { 's' }): the work inside is lost." }
        if (@($ticked | Where-Object { $_.Item.group -eq "install" }) -and -not $script:install) { $text += "`n`nThis includes the WebShip in use: it will not work until it is installed again." }
        if (-not (Ask $text "YesNo" "Warning")) { return }
    }
    $script:problems = @(); $ui.Log.Clear()
    Show-On "RunPage", "Bar"
    if (-not $ticked) { Start-Install; return }
    $ui.Head.Text = "Removing"; $ui.Sub.Text = "Leave this window open."; $ui.Status.Text = "Removing $($ticked.Count) item(s)"
    $list = Join-Path $Work "remove.txt"
    [IO.File]::WriteAllLines($list, [string[]]@($ticked | ForEach-Object { $_.Item.path }))
    $cmd = "$(Quote $Clean) -Yes -PathsFile $(Quote $list)"
    if ($script:look) { $cmd += " -Look " + (@($script:look | ForEach-Object { Quote $_ }) -join ",") }
    Start-Job2 "clean" $cmd {
        param($j)
        $ok = @($j.Lines | Where-Object { $_ -match '^WEBSHIP_CLEAN PASS' }).Count -gt 0
        $script:freed = "$(@($j.Lines | Where-Object { $_ -match '^\d+ deleted, ' })[0])" -replace ' deleted, ', ' removed, '
        if (-not $ok) { Show-End $false "Not everything could be removed" $(if ($script:install) { "WebShip was not installed. Solve what is listed below, then go back to the list and start again." } else { "Solve what is listed below, then go back to the list and start again." }) }
        elseif ($script:install) { Start-Install }
        else { Show-End $true "Done" $script:freed }
    }
}
function Start-Install {
    $ui.Head.Text = "Installing WebShip"
    $ui.Sub.Text = "This can take from a few minutes to more than an hour on a new PC. Leave this window open."
    $ui.Status.Text = "Downloading the latest version"
    Start-Job2 "install" "$(Quote $Get) -WaitForEpic 240" {
        param($j)
        $ok = @($j.Lines | Where-Object { $_ -match '^WEBSHIP_INSTALL PASS' }).Count -gt 0
        $git = @($j.Lines | Where-Object { $_ -match '^Get-WebShip: .+ is a git checkout' })[0]
        if ($git) {                                              # Get-WebShip.ps1 leaves a developer's own copy alone: not a fault
            $script:problems = @()
            Show-End $true "This is a development PC" "WebShip here is the git repository $($git -replace '^Get-WebShip: (.+?) is a git checkout.*$', '$1'), so it was not replaced. Nothing is wrong and there is nothing to do: git pull updates it."
        }
        elseif ($ok) { Show-End $true "WebShip is ready" "Next: open Unreal, then New Project > WebShip > WebXR (WebShip)." }
        else { Show-End $false "WebShip is not ready yet" "Solve what is listed below, then go back to the list and press the blue button again. What is already done is kept." }
    }
}
function Show-End([bool] $ok, [string] $head, [string] $sub) {
    $script:headline = $head
    $ui.Head.Text = $head; $ui.Sub.Text = $sub; $ui.Status.Text = ""
    $ui.Todo.Children.Clear()
    foreach ($p in $script:problems) { $t = New-Text $p.Text $(if ($p.Kind -eq "FAIL") { "#A32018" } else { "#5F4300" }) 13; $t.Margin = "0,3,0,3"; [void]$ui.Todo.Children.Add($t) }
    Show-On (@("RunPage", "Copy", "Back") + $(if ($script:problems) { "TodoBox" }))
    if ($Plan) { [void]$W.Dispatcher.BeginInvoke([Windows.Threading.DispatcherPriority]::Background, [Action] { Complete-Plan }) }
}

# ---------------------------------------------------------------- tests: ticks, presses and photographs the window by itself
function Save-Shot([string] $name) {
    $W.UpdateLayout()
    $b = New-Object Windows.Media.Imaging.RenderTargetBitmap([int]$W.ActualWidth, [int]$W.ActualHeight, 96, 96, [Windows.Media.PixelFormats]::Pbgra32)
    $b.Render($W)
    $e = New-Object Windows.Media.Imaging.PngBitmapEncoder
    $e.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($b))
    $s = [IO.File]::Create((Join-Path $Plan.out $name)); try { $e.Save($s) } finally { $s.Dispose() }
}
function Invoke-Plan {
    try {
        $script:first = @(Get-Ticked | ForEach-Object { $_.Item.path })
        if ($null -ne $Plan.tick) { foreach ($r in $script:rows) { $p = $r.Item.path; $r.Box.IsChecked = [bool]@($Plan.tick | Where-Object { $p.EndsWith($_) }) } }
        $ui.Install.IsChecked = [bool]$Plan.install
        Update-Go; $script:button = "$($ui.Go.Content)"
        Save-Shot "list.png"
        Start-Work
        if (-not $script:job) { Complete-Plan }
    } catch { Write-Host $_.Exception.Message $_.InvocationInfo.PositionMessage; $W.Close() }
}
function Complete-Plan {
    try {
        Save-Shot "end.png"
        $r = [ordered]@{ first = @($script:first); button = $script:button; asked = @($script:asked); headline = $script:headline; sub = $ui.Sub.Text; problems = @($script:problems | ForEach-Object { $_.Text }); log = $ui.Log.Text }
        [IO.File]::WriteAllText((Join-Path $Plan.out "result.json"), (ConvertTo-Json $r))
    } catch { Write-Host $_.Exception.Message $_.InvocationInfo.PositionMessage }
    $W.Close()
}

# ---------------------------------------------------------------- buttons, closing
$ui.Install.Add_Click({ Update-Go })
$ui.Go.Add_Click({ try { Start-Work } catch { Show-End $false "WebShip Setup stopped" $_.Exception.Message } })
$ui.Back.Add_Click({ $script:problems = @(); Start-Scan })
$ui.Copy.Add_Click({ try { [Windows.Clipboard]::SetText($ui.Head.Text + "`r`n" + $ui.Log.Text); $ui.Status.Text = "Copied" } catch { $ui.Status.Text = "The clipboard is busy, try again" } })
$ui.Folder.Add_Click({
    $d = New-Object Windows.Forms.FolderBrowserDialog
    $d.Description = "Search this folder too for WebShip projects and old installs"
    $d.ShowNewFolderButton = $false
    if ($d.ShowDialog() -eq "OK") { $script:look = @($script:look + $d.SelectedPath | Select-Object -Unique); Start-Scan }
})
$W.Add_Closing({
    param($sender, $e)
    if (-not $script:job) { return }
    if ($script:job.Kind -eq "clean") { [void](Ask "Still removing. Wait until it is finished, then close." "OKCancel" "Information"); $e.Cancel = $true; return }
    if ($script:job.Kind -eq "install" -and -not (Ask "WebShip is still being installed. Stop and close?`n`nYou can start WebShip Setup again later: what is already done is kept." "YesNo" "Warning")) { $e.Cancel = $true; return }
    $timer.Stop()
    if ($script:job -and -not $script:job.Proc.HasExited) { try { $script:job.Proc.Kill() } catch { } }      # only the script this window started
    $script:job = $null
})
$W.Add_ContentRendered({ Start-Scan })
if ($Plan) { $W.WindowStartupLocation = "Manual"; $W.Left = -20000; $W.Top = 0; $W.ShowActivated = $false; $W.ShowInTaskbar = $false }
try { [void]$W.ShowDialog() }
finally {
    Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
    # the folder WebShip-Setup.cmd made for this run
    if ((Split-Path -Leaf $PSScriptRoot) -match '^webship-setup-[0-9a-f]{32}$') { Remove-Item -LiteralPath $PSScriptRoot -Recurse -Force -ErrorAction SilentlyContinue }
}
exit 0
