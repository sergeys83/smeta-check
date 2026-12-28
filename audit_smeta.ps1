<#
.SYNOPSIS
  Аудит smeta-check: архив основной структуры + поиск узких мест.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\audit_smeta.ps1
#>
param(
    [string]$ProjectPath = ".",
    [string]$OutDir      = "",
    [switch]$NoArchive
)

$ErrorActionPreference = "Stop"
$ProjectPath = (Resolve-Path $ProjectPath).Path
if (-not $OutDir) { $OutDir = Join-Path $ProjectPath "_audit" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp  = Get-Date -Format "yyyyMMdd_HHmm"
$report = Join-Path $OutDir "report_smeta_$stamp.txt"
$zip    = Join-Path $OutDir "smeta-project_$stamp.zip"

# --- Исключения: зависимости, служебные и бинарные файлы ---
$excludedDirs = @('node_modules','.git','__pycache__','venv','.venv','.next',
                  'dist','build','.idea','.vscode','_audit','Unity','ToolDownloads')
$excludedExt  = @('.log','.zip','.7z','.rar','.gz','.pdf','.png','.jpg','.jpeg',
                  '.ico','.mp4','.gge','.xsd','.xml','.db','.sqlite','.woff','.woff2','.ttf')

$allFiles = Get-ChildItem -LiteralPath $ProjectPath -Recurse -File -Force -ErrorAction SilentlyContinue |
    Where-Object {
        $rel  = $_.FullName.Substring($ProjectPath.Length + 1)
        $segs = $rel -split '[\\/]'
        -not ($segs | Where-Object { $excludedDirs -contains $_ }) -and
        -not ($excludedExt -contains $_.Extension.ToLower())
    }

$bytes = ($allFiles | Measure-Object Length -Sum).Sum
if (-not $bytes) { $bytes = 0 }

$lines = @()
$lines += "=== AUDIT: smeta-check ==="
$lines += "Date: $(Get-Date -Format 'yyyy-MM-dd HH:mm') | Files: $($allFiles.Count) | Size: $([math]::Round($bytes/1MB,2)) MB"
$lines += "Path: $ProjectPath"
$lines += ""

# --- 1. .env в корне ---
if (Test-Path (Join-Path $ProjectPath ".env")) {
    $lines += "[!!!] .env в корне проекта: не коммитить, не архивировать, проверить .gitignore"
} else {
    $lines += "[OK] .env в корне не найден"
}
$lines += ""

# --- 2. Состав исходников ---
$lines += "--- FILE TYPES ---"
$codeExt = @('.py','.ts','.tsx','.js','.jsx','.json','.yaml','.yml','.sql','.md','.html','.css')
$codeFiles = $allFiles | Where-Object { $codeExt -contains $_.Extension.ToLower() }
$codeFiles | Group-Object Extension | Sort-Object Count -Descending |
    ForEach-Object {
        $s = ($_.Group | Measure-Object Length -Sum).Sum
        $lines += "{0,-8} {1,6} pcs  {2,8} MB" -f $_.Name, $_.Count, [math]::Round($s/1MB,2)
    }
$lines += ""

# --- 3. Тяжёлые файлы ---
$lines += "--- HEAVY FILES > 200 KB ---"
$bigFiles = $codeFiles | Where-Object { $_.Length -gt 200KB }
$bigFiles | Sort-Object Length -Descending |
    ForEach-Object { $lines += "{0,8} KB  {1}" -f [math]::Round($_.Length/1KB), $_.FullName.Substring($ProjectPath.Length + 1) }
if (-not $bigFiles) { $lines += "none" }
$lines += ""

# --- 4. Кандидаты на рефакторинг: монолиты правил ---
$lines += "--- REFACTOR CANDIDATES (rules/validate, > 50 KB) ---"
$ruleCandidates = $codeFiles | Where-Object {
    ($_.Name -match '(?i)rule|check|valid|business') -and $_.Length -gt 50KB
}
$ruleCandidates | Sort-Object Length -Descending |
    ForEach-Object { $lines += "{0,8} KB  {1}" -f [math]::Round($_.Length/1KB), $_.FullName.Substring($ProjectPath.Length + 1) }
if (-not $ruleCandidates) { $lines += "none" }
$lines += ""

# --- 5. Секреты в коде ---
$secretRe = "(?i)(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*['`"][^'`"]{8,}['`"]"
$hits = @()
foreach ($f in ($codeFiles | Where-Object { $_.Extension -match '^\.(py|ts|js|json|ya?ml|env|cfg|ini|toml)$' })) {
    $m = Select-String -LiteralPath $f.FullName -Pattern $secretRe -ErrorAction SilentlyContinue
    if ($m) { $hits += $m }
}
$lines += "--- POSSIBLE HARDCODED SECRETS: $($hits.Count) ---"
$hits | Select-Object -First 20 |
    ForEach-Object { $lines += "{0}:{1}  {2}" -f $_.Path.Substring($ProjectPath.Length+1), $_.LineNumber, $_.Line.Trim() }
if (-not $hits) { $lines += "none" }
$lines += ""

# --- 6. Готовность к деплою ---
$lines += "--- DEPLOY READINESS ---"
foreach ($c in @(
    @{F='docker-compose.yml'; P='.'},
    @{F='Dockerfile';         P='.'},
    @{F='Dockerfile';         P='backend'},
    @{F='requirements.txt';   P='backend'},
    @{F='package.json';       P='frontend'},
    @{F='.gitignore';         P='.'},
    @{F='.env.example';       P='.'}
)) {
    $found = Test-Path (Join-Path $ProjectPath (Join-Path $c.P $c.F))
    $lines += "{0} {1}/{2}" -f $(if ($found) {'[OK] '} else {'[NO] '}), $c.P, $c.F
}
$lines += ""

# --- 7. Вес зависимостей ---
foreach ($d in @(
    @{N='node_modules'; P='frontend'},
    @{N='venv';         P='backend'}
)) {
    $dir = Join-Path $ProjectPath (Join-Path $d.P $d.N)
    if (Test-Path $dir) {
        $s = (Get-ChildItem -LiteralPath $dir -Recurse -File -ErrorAction SilentlyContinue |
              Measure-Object Length -Sum).Sum
        if (-not $s) { $s = 0 }
        $lines += "{0}/{1}: {2} MB (not in archive)" -f $d.P, $d.N, [math]::Round($s/1MB,1)
    }
}

# --- 8. Архив ---
if (-not $NoArchive) {
    $lines += ""
    $lines += "--- ARCHIVE ---"
    if ($allFiles.Count -eq 0) {
        $lines += "nothing to archive"
    } else {
        $relPaths = @($allFiles | ForEach-Object { $_.FullName.Substring($ProjectPath.Length + 1) })
        $batchSize = 500
        $done = 0
        Push-Location $ProjectPath
        try {
            for ($i = 0; $i -lt $relPaths.Count; $i += $batchSize) {
                $last = [math]::Min($i + $batchSize - 1, $relPaths.Count - 1)
                $batch = $relPaths[$i..$last]
                if ($i -eq 0) { Compress-Archive -Path $batch -DestinationPath $zip -Force }
                else          { Compress-Archive -Path $batch -DestinationPath $zip -Update }
                $done += $batch.Count
                if ($relPaths.Count -gt 100) {
                    Write-Progress -Activity "Archiving" -Status "$done / $($relPaths.Count)" `
                        -PercentComplete (100 * $done / $relPaths.Count)
                }
            }
        } finally { Pop-Location }
        $zsize = (Get-Item $zip).Length
        $lines += "$zip | $([math]::Round($zsize/1MB,2)) MB | files: $($relPaths.Count)"
    }
}

[System.IO.File]::WriteAllLines($report, $lines, [System.Text.UTF8Encoding]::new($true))

Write-Host "Done."
Write-Host "Report: $report"
if (-not $NoArchive -and (Test-Path $zip)) { Write-Host "Archive: $zip" }
