# Fixer Desktop installer (11-20). One line in PowerShell:
#
#   irm https://raw.githubusercontent.com/jimas21/fixer/main/desktop/install.ps1 | iex
#
# or run it from a checkout:  powershell -ExecutionPolicy Bypass -File desktop\install.ps1
#
# Installs into D:\FixerDesktop (FIXER_HOME to change): Python 3.12 and the server's libraries exactly as locked in
# requirements-lock.txt, the Basalt chat engine 0.11.0 with its own Python libraries (its uv.lock) and NVIDIA's cuBLAS,
# ComfyUI 0.49.0 with its own libraries (comfyui-lock.txt) for pictures, video and songs, the server files, and the tray
# at login. Re-running it repairs or updates; finished parts are skipped. An older ComfyUI is renamed, not deleted.
# No models are downloaded here. Chat models are your choice: put a .basalt file in basalt\model. The phone fetches the
# picture, video and song models you choose.
# Your styles (recipes.json) are private and not in the repo: copy yours into the install folder to have them.
#
# Options (environment variables): FIXER_HOME, FIXER_REF (git branch or tag, default main), FIXER_NO_STARTUP=1 (no
# tray at login), FIXER_NO_START=1 (don't start it at the end).

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"                  # Invoke-WebRequest is many times slower with the bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$HomeDir = if ($env:FIXER_HOME) { $env:FIXER_HOME } else { "D:\FixerDesktop" }
$Ref = if ($env:FIXER_REF) { $env:FIXER_REF } else { "main" }
$Raw = "https://raw.githubusercontent.com/jimas21/fixer/$Ref/desktop"
$UvVersion = "0.13.5"
$PlaywrightVersion = "1.66.1"
$NvCodecVersion = "3.0.0"                                 # the same in requirements.txt
# The chat engine. SHA-256 as GitHub publishes it for the release file (2026-12-25).
$BasaltVersion = "0.11.0"
$BasaltName = "basalt-v$BasaltVersion-windows-x64"
$BasaltSha = "9858b53058cb57808cb44b49049cc90360767dee3efe430eceeefa06fdb1db65"
# The Basalt download has no cuBLAS: it comes from NVIDIA. SHA-256 from NVIDIA's redistrib_13.5.0.json.
$CublasVersion = "13.10.0.20"
$CublasSha = "468d90ff5680fd08fd9130e6e443c6e0c934f2f98b6ae4189960b9d9039e8969"
# ComfyUI. GitHub publishes no hash for its source zips, so the unpacked files are checked instead: one SHA-256 over
# every file's name and SHA-256 (Get-TreeSha), taken from the working PC, whose files matched tag v0.49.0 exactly.
$ComfyVersion = "0.49.0"
$ComfyTreeSha = "49de18cac54fe9be624dcc97b332c01c09dbcc39d0af93c4a36e1661adc8a9f6"
# Torch: the server and ComfyUI each have their own.
$Torch = @("torch==2.11.0", "torchvision==0.26.0")
$TorchIndex = "https://download.pytorch.org/whl/cu128"
$ComfyTorch = @("torch==2.14.1", "torchvision==0.29.1", "torchaudio==2.11.0")
$ComfyTorchIndex = "https://download.pytorch.org/whl/cu130"
$Files = @("fixer_desktop.py", "brain_agent.py", "brain_files.py", "brain_memory.py", "brain_skills.py", "skill_store.py", "capabilities.py", "browser_service.py", "video_scan.py", "fixer_secure.py", "comfy_guard.py", "tray.py", "taehv.py", "pair.py", "fixerctl.py", "client_test.py",
           "trace_test.py", "browser_test.py", "fixer_update.py", "fixer_self.py", "fixer_box.py", "fixer_work.py", "fixer_role.py", "fixer_yes.py", "fixer_hands.py", "fixer_ask.py", "fixer_fetch.py", "fixer_place.py", "fixer_blind.py", "fixer_knobs.py", "fixer_learn.py", "fixer_links.py", "fixer_courier.py", "fixer_wall.py", "fixer_term.py", "fixer_code.py", "fixer_tools.py", "fixer_engines.py", "tool_starters.py", "fixer_probe.py", "fixer_anchor.py", "fixer_drill.py", "fixer_tunnel.py", "fixer_flows.py", "uninstall.ps1", "requirements.txt", "requirements-lock.txt", "comfyui-lock.txt",
           "prompt_toggles.json", "phone_config.json", "local.example.json")

function Step($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Done($t) { Write-Host "   $t" -ForegroundColor DarkGray }

function Get-File($url, $dest, $sha = "") {
    for ($i = 1; $i -le 3; $i++) {
        try { Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing -Headers @{ "User-Agent" = "FixerInstaller/1" }; break }
        catch { if ($i -eq 3) { throw "Couldn't download $url : $($_.Exception.Message)" }; Start-Sleep -Seconds (3 * $i) }
    }
    if ($sha) {                                        # a file that is not the one recorded here is never unpacked or run
        $got = (Get-FileHash -Path $dest -Algorithm SHA256).Hash
        if ($got -ne $sha) {
            Remove-Item $dest -Force -ErrorAction SilentlyContinue
            throw "The download of $url is not the file this installer expects (SHA-256 $got). Nothing was installed from it."
        }
    }
}

function Expand-Into($zip, $dest) {
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    Expand-Archive -Path $zip -DestinationPath $dest -Force
}

function New-TempFolder($name) {                        # inside the install folder, empty
    $p = Join-Path $HomeDir "tmp\$name"
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $p | Out-Null
    return $p
}

function Get-TreeSha($root) {
    $base = (Get-Item -LiteralPath $root).FullName.TrimEnd('\')
    [string[]]$names = @(Get-ChildItem -LiteralPath $base -Recurse -File -Force | ForEach-Object { $_.FullName.Substring($base.Length + 1).Replace('\', '/') })
    [Array]::Sort($names, [StringComparer]::Ordinal)
    $list = New-Object System.Text.StringBuilder
    foreach ($n in $names) {
        $h = (Get-FileHash -LiteralPath (Join-Path $base $n) -Algorithm SHA256).Hash.ToLower()
        [void]$list.Append("$n $h`n")
    }
    $sha = [Security.Cryptography.SHA256]::Create()
    return ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($list.ToString())))).Replace("-", "").ToLower()
}

Write-Host "Fixer Desktop installer -> $HomeDir" -ForegroundColor White

Step "Checking this computer"
try { $gpu = (& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader) 2>$null } catch { $gpu = $null }
if ($gpu) {
    Done "Graphics card: $gpu"
    $driver = (@($gpu)[0] -split ",")[-1].Trim()
    if ($driver -match '^(\d+)\.' -and [int]$Matches[1] -lt 580) { Write-Warning "Chat needs NVIDIA driver 580 or newer (this one is $driver). Update the driver." }
} else { Write-Warning "No NVIDIA graphics card found. Pictures need one, and chat needs an RTX 50-series card." }
$free = [math]::Round((Get-PSDrive ($HomeDir.Substring(0, 1))).Free / 1GB)
Done "Free space on $($HomeDir.Substring(0, 2)): $free GB (the install is about 25 GB, models extra)"
New-Item -ItemType Directory -Force -Path $HomeDir | Out-Null

Step "uv (Python installer)"
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) {
    Invoke-RestMethod "https://astral.sh/uv/$UvVersion/install.ps1" | Invoke-Expression
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    $uv = (Get-Command uv -ErrorAction Stop).Source
}
Done $uv

Step "Server files"
$here = if ($PSScriptRoot) { $PSScriptRoot } else { "" }
$local = $here -and (Test-Path (Join-Path $here "fixer_desktop.py"))
foreach ($f in $Files) {
    $dest = Join-Path $HomeDir $f
    if ($f -in @("phone_config.json", "prompt_toggles.json") -and (Test-Path $dest)) { continue }   # yours win
    if ($local) { Copy-Item (Join-Path $here $f) $dest -Force } else { Get-File "$Raw/$f" $dest }
}
Done ($(if ($local) { "copied from $here" } else { "downloaded from GitHub ($Ref)" }))

Step "Python and the server's libraries"
$py = Join-Path $HomeDir "venv\Scripts\python.exe"
if (-not (Test-Path $py)) { & $uv venv --python 3.12 (Join-Path $HomeDir "venv"); if ($LASTEXITCODE) { throw "venv failed" } }
& $uv pip install --python $py @Torch --index-url $TorchIndex
if ($LASTEXITCODE) { throw "torch install failed" }
& $uv pip install --python $py -r (Join-Path $HomeDir "requirements-lock.txt")
if ($LASTEXITCODE) { throw "library install failed" }
Done "venv ready"

# Optional: NVIDIA's decoder, for scans that keep their frames in card memory. NON-FATAL: without it they go through
# ordinary memory. Not in requirements-lock.txt, whose failure would stop the install.
Step "Card decoder (optional)"
& $uv pip install --python $py "PyNvVideoCodec==$NvCodecVersion"
if ($LASTEXITCODE) { Write-Warning "The optional card decoder didn't install. Fixer works without it." } else { Done "PyNvVideoCodec ready" }

if ($env:FIXER_NO_BROWSER -ne "1") {
    # Optional: stock headless Chromium (Playwright) for the browser capability -- pages that only fill in with JavaScript.
    # Installed on its own and NON-FATAL: Fixer runs fine without it, and the browser tools are simply not offered.
    Step "Browser capability (optional)"
    try {
        & $uv pip install --python $py "playwright==$PlaywrightVersion"
        if ($LASTEXITCODE) { throw "pip install playwright failed" }
        $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $HomeDir "browsers"      # not AppData: see BROWSER_HOME in fixer_desktop.py
        & $py -m playwright install chromium
        if ($LASTEXITCODE) { throw "chromium download failed" }
        Done "Playwright + Chromium ready (headless browser service on 127.0.0.1:3000)"
    } catch {
        Write-Warning "The optional browser capability didn't install ($($_.Exception.Message)). Fixer works without it; re-run the installer (or set FIXER_NO_BROWSER=1 to skip) to try again."
    }
}

Step "Basalt $BasaltVersion (chat)"
$engine = Join-Path $HomeDir "basalt\engine\$BasaltName"
$basalt = Join-Path $engine "bin\basalt.exe"
$models = Join-Path $HomeDir "basalt\model"
New-Item -ItemType Directory -Force -Path (Join-Path $HomeDir "basalt\engine"), $models | Out-Null
$parts = "bin\basalt.exe", "bin\cublas64_13.dll", "bin\cublasLt64_13.dll", "pyproject.toml", "uv.lock"
if (@($parts | Where-Object { -not (Test-Path (Join-Path $engine $_)) }).Count) {
    # put together in a temporary folder first: Fixer must never find half an engine
    $tmp = New-TempFolder "basalt"
    Get-File "https://github.com/jesdga95/basalt/releases/download/v$BasaltVersion/$BasaltName.zip" "$tmp\basalt.zip" $BasaltSha
    Expand-Into "$tmp\basalt.zip" "$tmp\engine"
    $top = Get-ChildItem "$tmp\engine" -Recurse -Filter "pyproject.toml" | Sort-Object { $_.FullName.Length } | Select-Object -First 1
    if (-not $top) { throw "The Basalt download doesn't look as expected (no pyproject.toml)." }
    $top = $top.Directory.FullName
    Get-File "https://developer.download.nvidia.com/compute/cuda/redist/libcublas/windows-x86_64/libcublas-windows-x86_64-$CublasVersion-archive.zip" "$tmp\cublas.zip" $CublasSha
    Expand-Into "$tmp\cublas.zip" "$tmp\cublas"
    foreach ($dll in "cublas64_13.dll", "cublasLt64_13.dll") {
        $found = Get-ChildItem "$tmp\cublas" -Recurse -Filter $dll | Select-Object -First 1
        if (-not $found) { throw "NVIDIA's download doesn't hold $dll." }
        Copy-Item $found.FullName (Join-Path $top "bin\$dll") -Force
    }
    if (Test-Path $engine) { Remove-Item -LiteralPath $engine -Recurse -Force }
    Move-Item $top $engine
    Remove-Item $tmp -Recurse -Force
}
& $uv sync --frozen --python 3.14 --project $engine     # its .venv, at the versions in its uv.lock
if ($LASTEXITCODE) { throw "Basalt library install failed" }
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $basalt doctor --port 0                               # Basalt's own check of the driver, card and libraries (any free port: Fixer picks its own)
if ($LASTEXITCODE) { Write-Warning "Basalt's check reported a problem (above). Chat may not start until it is fixed." }
$ErrorActionPreference = $prevEap
Done "Basalt ready"
if (Test-Path (Join-Path $HomeDir "llama\llama-server.exe")) { Done "The old llama folder is no longer used. You can delete it." }

Step "ComfyUI $ComfyVersion (pictures, video, songs)"
$comfy = Join-Path $HomeDir "comfyui"
$have = ""
$versionFile = Join-Path $comfy "comfyui_version.py"
if ((Test-Path (Join-Path $comfy "main.py")) -and (Test-Path $versionFile)) {
    if ((Get-Content $versionFile -Raw) -match '__version__\s*=\s*["'']([\d.]+)') { $have = $Matches[1] }
}
if ($have -and [version]$have -gt [version]$ComfyVersion) {
    Write-Warning "ComfyUI $have is newer than this installer's $ComfyVersion. It is left as it is."
} else {
    if ($have -ne $ComfyVersion) {
        $tmp = New-TempFolder "comfy"
        Get-File "https://github.com/Comfy-Org/ComfyUI/archive/refs/tags/v$ComfyVersion.zip" "$tmp\comfy.zip"
        Expand-Into "$tmp\comfy.zip" "$tmp\src"
        $inner = Get-ChildItem "$tmp\src" -Directory | Where-Object { $_.Name -like "ComfyUI-*" } | Select-Object -First 1
        if (-not $inner) { throw "The ComfyUI download doesn't look as expected." }
        if ((Get-TreeSha $inner.FullName) -ne $ComfyTreeSha) {
            Remove-Item $tmp -Recurse -Force
            throw "The ComfyUI download is not the files this installer expects. Nothing was installed from it."
        }
        if (Test-Path $comfy) {
            $old = "$comfy-old-$(if ($have) { $have } else { 'unknown' })"
            if (Test-Path $old) { $old = "$old-$(Get-Date -Format yyyyMMdd-HHmmss)" }
            try { [IO.Directory]::Move($comfy, $old) }
            catch { throw "The old ComfyUI folder is in use. Turn Fixer off (its icon by the clock), then run the installer again." }
            Done "The old ComfyUI is kept in $old"
        }
        Move-Item $inner.FullName $comfy
        Remove-Item $tmp -Recurse -Force
    }
    $cpy = Join-Path $comfy ".venv\Scripts\python.exe"
    if (-not (Test-Path $cpy)) { & $uv venv --python 3.12 (Join-Path $comfy ".venv"); if ($LASTEXITCODE) { throw "ComfyUI venv failed" } }
    & $uv pip install --python $cpy @ComfyTorch --index-url $ComfyTorchIndex
    if ($LASTEXITCODE) { throw "ComfyUI torch install failed" }
    & $uv pip install --python $cpy -r (Join-Path $HomeDir "comfyui-lock.txt")
    if ($LASTEXITCODE) { throw "ComfyUI library install failed" }
    Done "ComfyUI ready"
}

if ($env:FIXER_NO_STARTUP -ne "1") {
    Step "Start with Windows"
    $lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "Fixer Desktop.lnk"
    $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
    $s.TargetPath = Join-Path $HomeDir "venv\Scripts\pythonw.exe"
    $s.Arguments = '"' + (Join-Path $HomeDir "tray.py") + '"'
    $s.WorkingDirectory = $HomeDir
    $s.Description = "Fixer Desktop tray"
    $s.Save()
    Done $lnk
}

Step "Checking the install"
$env:FIXER_HOME = $HomeDir
$bad = 1
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"                       # Windows PowerShell 5.1 turns a library's stderr warning into an error
Push-Location $HomeDir
try {
    # from the install folder, so the server file itself is imported too, along with the libraries it and the tray need
    & $py -c "import sys; sys.path.insert(0, '.'); import aiohttp, cryptography, PIL, torch, yt_dlp, av, diffusers, transformers, pystray, fixer_desktop; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())"
    $bad = $LASTEXITCODE
}
finally { Pop-Location; $ErrorActionPreference = $prevEap }
if ($bad) { throw "The install didn't check out." }

if ($env:FIXER_NO_START -ne "1") {
    Step "Starting Fixer Desktop"
    $env:FIXER_HOME = $HomeDir
    & $py (Join-Path $HomeDir "fixerctl.py") start
}

Write-Host ""
Write-Host "Fixer Desktop is installed." -ForegroundColor Green
Write-Host "To pair your iPhone: right-click the Fixer icon by the clock -> Pair a phone, and scan the code in the app."
if (Get-ChildItem $models -Filter "*.basalt" -ErrorAction SilentlyContinue) { Write-Host "Chat models are read from $models" }
else { Write-Host "To chat, put a .basalt model file in $models (Fixer knows the Qwen4, Muse Glimmer and Mistral 5 families)." }
Write-Host "For Fixer to update itself, run once from a copy of the project: python desktop\fixerctl.py deploy --kernel"
