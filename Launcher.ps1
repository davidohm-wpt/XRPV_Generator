# WIPOTEC AIO Software - splash launcher.
# Shows a small branded window with one progress bar while Run_PV.bat runs hidden in the
# background, and follows its progress through %TEMP%\xrpv_launch_status.txt ("step:...",
# "ready", "error:..."). Run_PV.bat still does all the real work, so it also keeps working
# on its own if this window cannot be used.
# Testing: Launcher.ps1 -Demo ok|error [-Snapshot <folder>] shows the window without starting anything.
param(
    [string]$Demo = '',
    [string]$Snapshot = ''
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$dir     = Split-Path -Parent $MyInvocation.MyCommand.Path
$bat     = Join-Path $dir 'Run_PV.bat'
$log     = Join-Path $dir 'launcher.log'
$status  = Join-Path $env:TEMP 'xrpv_launch_status.txt'
$version = 'unknown'
try { $version = (Get-Content (Join-Path $dir 'VERSION.txt') -TotalCount 1).Trim() } catch { }

# WIPOTEC colours (www.wipotec.com)
$teal     = [System.Drawing.Color]::FromArgb(0, 154, 163)
$tealDark = [System.Drawing.Color]::FromArgb(0, 107, 112)
$ink      = [System.Drawing.Color]::FromArgb(77, 77, 77)
$muted    = [System.Drawing.Color]::FromArgb(140, 140, 140)
$track    = [System.Drawing.Color]::FromArgb(230, 230, 230)
$errRed   = [System.Drawing.Color]::FromArgb(176, 42, 55)
$W = 480; $H = 250

# ---------- window ----------
$form = New-Object System.Windows.Forms.Form
$form.Text = 'WIPOTEC AIO Software'
$form.FormBorderStyle = 'None'
$form.StartPosition = 'CenterScreen'
$form.ClientSize = New-Object System.Drawing.Size($W, $H)
$form.BackColor = [System.Drawing.Color]::White
$form.ShowInTaskbar = $true
# Started from a hidden process, Windows will not bring the window to the front on its own;
# keep it on top while loading (released again on error or when it closes).
$form.TopMost = $true
try { $form.Icon = New-Object System.Drawing.Icon (Join-Path $dir 'wipotec2.ico') } catch { }
$form.Add_Paint({ param($s, $e)
    $pen = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(214, 214, 214), 1)
    $e.Graphics.DrawRectangle($pen, 0, 0, $s.ClientSize.Width - 1, $s.ClientSize.Height - 1)
})
# drag the window by any empty area
$script:drag = $null
$form.Add_MouseDown({ param($s, $e) $script:drag = $e.Location })
$form.Add_MouseMove({ param($s, $e) if ($script:drag) { $form.Location = New-Object System.Drawing.Point(($form.Left + $e.X - $script:drag.X), ($form.Top + $e.Y - $script:drag.Y)) } })
$form.Add_MouseUp({ $script:drag = $null })

$stripe = New-Object System.Windows.Forms.Panel
$stripe.SetBounds(0, 0, $W, 5); $stripe.BackColor = $teal
$form.Controls.Add($stripe)

# logo (the same picture the reports use, read from assets.py) or a text fallback
$logo = New-Object System.Windows.Forms.PictureBox
$logo.SetBounds(32, 30, 170, 38); $logo.SizeMode = 'Zoom'
try {
    $m = [regex]::Match((Get-Content (Join-Path $dir 'assets.py') -Raw), 'LOGO_HEADER_URI\s*=\s*"data:image/png;base64,([A-Za-z0-9+/=]+)"')
    $bytes = [Convert]::FromBase64String($m.Groups[1].Value)
    $logo.Image = [System.Drawing.Image]::FromStream((New-Object System.IO.MemoryStream(, $bytes)))
} catch {
    $logo.Visible = $false
    $t = New-Object System.Windows.Forms.Label
    $t.Text = 'WIPOTEC'; $t.Font = New-Object System.Drawing.Font('Segoe UI Semibold', 18); $t.ForeColor = $ink
    $t.SetBounds(30, 28, 200, 40); $form.Controls.Add($t)
}
$form.Controls.Add($logo)

$ver = New-Object System.Windows.Forms.Label
$ver.Text = "v$version"; $ver.Font = New-Object System.Drawing.Font('Segoe UI', 10); $ver.ForeColor = $muted; $ver.TextAlign = 'MiddleRight'
$ver.SetBounds(($W - 152), 36, 120, 24)
$form.Controls.Add($ver)

$title = New-Object System.Windows.Forms.Label
$title.Text = 'AIO Software'; $title.Font = New-Object System.Drawing.Font('Segoe UI Light', 20); $title.ForeColor = $ink
$title.SetBounds(30, 82, 300, 38)
$form.Controls.Add($title)

$sub = New-Object System.Windows.Forms.Label
$sub.UseMnemonic = $false; $sub.Text = 'Service tools & certificates'; $sub.Font = New-Object System.Drawing.Font('Segoe UI Semibold', 10); $sub.ForeColor = $teal
$sub.SetBounds(33, 120, 300, 22)
$form.Controls.Add($sub)

# ---------- one progress bar ----------
$state = New-Object System.Windows.Forms.Label
$state.Text = 'Starting...'; $state.Font = New-Object System.Drawing.Font('Segoe UI', 9); $state.ForeColor = $muted
$state.SetBounds(32, 156, 300, 20)
$form.Controls.Add($state)

$pct = New-Object System.Windows.Forms.Label
$pct.Text = '0%'; $pct.Font = New-Object System.Drawing.Font('Segoe UI Semibold', 11); $pct.ForeColor = $teal; $pct.TextAlign = 'MiddleRight'
$pct.SetBounds(($W - 112), 152, 80, 24)
$form.Controls.Add($pct)

$trackPanel = New-Object System.Windows.Forms.Panel
$trackPanel.SetBounds(32, 180, ($W - 64), 10); $trackPanel.BackColor = $track
$fill = New-Object System.Windows.Forms.Panel
$fill.SetBounds(0, 0, 0, 10); $fill.BackColor = $teal
$trackPanel.Controls.Add($fill)
$form.Controls.Add($trackPanel)

$note = New-Object System.Windows.Forms.Label
$note.UseMnemonic = $false
$note.SetBounds(30, 198, ($W - 60), 40); $note.Font = New-Object System.Drawing.Font('Segoe UI', 9); $note.ForeColor = $muted
$form.Controls.Add($note)

$btnLog = New-Object System.Windows.Forms.Button
$btnLog.Text = 'Show details'; $btnLog.SetBounds(($W - 232), ($H - 42), 104, 28); $btnLog.Visible = $false
$btnLog.Add_Click({ if (Test-Path $log) { Start-Process notepad.exe -ArgumentList ('"' + $log + '"') } })
$btnClose = New-Object System.Windows.Forms.Button
$btnClose.Text = 'Close'; $btnClose.SetBounds(($W - 122), ($H - 42), 90, 28); $btnClose.Visible = $false
$btnClose.Add_Click({ $form.Close() })
$form.Controls.Add($btnLog); $form.Controls.Add($btnClose)

# ---------- progress ----------
# Each stage of Run_PV.bat moves the bar to its milestone; while a stage runs the bar keeps
# creeping slowly towards the next one, so it never looks frozen. "ready" fills it to 100%.
$script:shown = 0.0
$script:target = 3.0
$script:cap = 18.0
$script:done = $false
$script:closing = $false
$script:stage = 0
$script:serverSince = $null
$script:proc = $null
$script:snapMid = $false

function Set-Stage([int]$n, [double]$target, [double]$cap) {
    if ($n -le $script:stage) { return }
    $script:stage = $n; $script:target = $target; $script:cap = $cap
}

function Save-Snapshot([string]$name) {
    if (-not $Snapshot) { return }
    try {
        $bmp = New-Object System.Drawing.Bitmap($form.Width, $form.Height)
        $form.DrawToBitmap($bmp, (New-Object System.Drawing.Rectangle(0, 0, $form.Width, $form.Height)))
        $bmp.Save((Join-Path $Snapshot "$name.png"), [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
    } catch { }
}

function Show-Error([string]$msg) {
    $script:done = $true
    $fill.BackColor = $errRed
    $pct.ForeColor = $errRed; $pct.Text = 'Error'
    $state.ForeColor = $errRed; $state.Text = 'The program could not start.'
    $note.SetBounds(30, 198, ($W - 270), 46); $note.ForeColor = $errRed; $note.Text = $msg
    $btnLog.Visible = $true; $btnClose.Visible = $true
    $form.TopMost = $false
    Save-Snapshot 'error'
    if ($Demo) { $t2 = New-Object System.Windows.Forms.Timer; $t2.Interval = 1500; $t2.Add_Tick({ $this.Stop(); $form.Close() }); $t2.Start() }
}

function Read-Status {
    if ($Demo) {
        $s = ((Get-Date) - $script:demoStart).TotalSeconds
        $plan = @(@(0.5, 'step:checks'), @(1.2, 'step:packages'), @(1.9, 'step:font'), @(2.5, 'step:server'), @(4.0, 'step:open'))
        if ($Demo -eq 'error') { $plan += , @(5.0, 'error:The server stopped while starting - click Show details to see why.') }
        else { $plan += , @(5.0, 'ready') }
        $line = $null
        foreach ($p in $plan) { if ($s -ge $p[0]) { $line = $p[1] } }
        return $line
    }
    try { if (Test-Path $status) { return (Get-Content $status -TotalCount 1 -ErrorAction Stop).Trim() } } catch { }
    return $null
}

# ---------- start Run_PV.bat hidden ----------
$script:demoStart = Get-Date
if (-not $Demo) {
    try { Remove-Item $status -Force -ErrorAction SilentlyContinue } catch { }
    $env:XRPV_SPLASH = '1'
    # Everything runs hidden: git must never wait for a password or open a sign-in window.
    $env:GIT_TERMINAL_PROMPT = '0'
    $env:GCM_INTERACTIVE = 'never'
    try {
        $script:proc = Start-Process -FilePath $env:ComSpec -ArgumentList ('/c ""' + $bat + '" > "' + $log + '" 2>&1"') `
            -WorkingDirectory $dir -WindowStyle Hidden -PassThru
    } catch {
        Show-Error 'Could not start Run_PV.bat. Open the program folder and double-click Run_PV.bat instead.'
    }
}

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 60
$timer.Add_Tick({
    # move the bar
    if ($script:shown -lt $script:target) {
        $script:shown += [Math]::Max(0.8, ($script:target - $script:shown) * 0.18)
        if ($script:shown -gt $script:target) { $script:shown = $script:target }
    } elseif ($script:shown -lt $script:cap -and -not $script:done) {
        $script:shown += 0.05
    }
    $p = [int][Math]::Floor($script:shown)
    $fill.Width = [int]($trackPanel.Width * $p / 100)
    if (-not ($script:done -and $pct.Text -eq 'Error')) { $pct.Text = "$p%" }
    if (-not $script:snapMid -and $p -ge 45) { $script:snapMid = $true; Save-Snapshot 'progress' }

    if ($script:closing) {
        if ($p -ge 100 -and -not $script:closeTimer) {
            $state.Text = 'Ready'
            Save-Snapshot 'ready'
            $script:closeTimer = New-Object System.Windows.Forms.Timer
            $script:closeTimer.Interval = 700
            $script:closeTimer.Add_Tick({ $this.Stop(); $form.Close() })
            $script:closeTimer.Start()
        }
        return
    }
    if ($script:done) { return }

    $line = Read-Status
    if ($line) {
        switch -Regex ($line) {
            '^step:(checks|python|gtk)$' { Set-Stage 1 20 38 }
            '^step:packages$'            { Set-Stage 2 40 58 }
            '^step:installing$'          { Set-Stage 2 40 74; $note.Text = 'First start on this PC: installing program components (needs internet). This can take a few minutes.' }
            '^step:font$'                { Set-Stage 3 60 73 }
            '^step:server$'              { if ($script:stage -lt 4) { $script:serverSince = Get-Date }; Set-Stage 4 75 90 }
            '^step:open$'                { Set-Stage 5 92 98 }
            '^ready$'                    {
                $script:done = $true; $script:closing = $true
                $script:target = 100; $script:cap = 100
                $state.Text = 'Opening the app...'
                return
            }
            '^error:(.*)$'               { Show-Error $Matches[1]; return }
        }
    }
    $state.Text = $(if ($script:stage -ge 5) { 'Opening the app...' } elseif ($script:stage -eq 0) { 'Checking for updates...' } else { 'Loading...' })
    if ($script:stage -eq 4 -and $script:serverSince -and ((Get-Date) - $script:serverSince).TotalSeconds -gt 8) {
        $note.Text = 'Still starting... if Windows asks about python.exe in a firewall window, click "Allow access".'
    }
    if ($script:proc -and $script:proc.HasExited -and -not $script:done) {
        Start-Sleep -Milliseconds 300
        $last = $null
        try { $last = (Get-Content $status -TotalCount 1 -ErrorAction Stop).Trim() } catch { }
        if ($last -ne 'ready' -and $last -notlike 'error:*') {
            Show-Error 'The launcher stopped before the app was ready. Click "Show details" to see what happened.'
        }
    }
})
$timer.Start()
$form.Add_Shown({ $form.Activate() })
[void]$form.ShowDialog()
$timer.Stop()
