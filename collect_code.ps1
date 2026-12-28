<#
.SYNOPSIS
  Собирает исходники smeta-check в один текстовый файл для передачи на анализ.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\collect_code.ps1
#>
param(
    [string]$ProjectPath = ".",
    [string]$OutFile     = "",
    [int]$MaxPartMB      = 20        # если кода больше — разобьёт на части
)

$ErrorActionPreference = "Stop"
$ProjectPath = (Resolve-Path $ProjectPath).Path
if (-not $OutFile) { $OutFile = Join-Path $env:TEMP ("code_" + (Get-Date -Format "yyyyMMdd_HHmm") + ".txt") }

$excludedDirs = @('node_modules','__pycache__','venv','.venv','.next','dist','build',
                  '.idea','.vscode','_audit','_pack','.git','uploads','Unity','ToolDownloads')
$includeExt = @('.py','.ts','.tsx','.js','.jsx','.json','.yaml','.yml','.sql',
                '.md','.css','.html','.env.example','')
$includeExt = @('.py','.ts','.tsx','.js','.jsx','.json','.yaml','.yml','.sql','.md','.css','.html')

$files = Get-ChildItem -LiteralPath $ProjectPath -Recurse -File -Force -ErrorAction SilentlyContinue |
    Where-Object {
        if ($_.Name -match '^\.env$') { return $false }          # секреты не собираем никогда
        $rel  = $_.FullName.Substring($ProjectPath.Length + 1)
        $segs = $rel -split '[\\/]'
        if ($segs.Count -gt 1 -and $segs[0] -notin @('frontend','backend','infra')) { return $false }
        -not ($segs | Where-Object { $excludedDirs -contains $_ }) -and
        ($includeExt -contains $_.Extension.ToLower())
    } | Sort-Object FullName

if ($files.Count -eq 0) { Write-Host "No files found." -ForegroundColor Yellow; return }

$sb = New-Object System.Text.StringBuilder
foreach ($f in $files) {
    $rel = $f.FullName.Substring($ProjectPath.Length + 1)
    [void]$sb.AppendLine()
    [void]$sb.AppendLine("========== FILE: $rel ==========")
    try   { [void]$sb.AppendLine([System.IO.File]::ReadAllText($f.FullName)) }
    catch { [void]$sb.AppendLine("<unable to read: $($_.Exception.Message)>") }
}
[void]$sb.AppendLine()
[void]$sb.AppendLine("========== END OF PROJECT ==========")
[void]$sb.AppendLine("Files: $($files.Count) | Generated: $(Get-Date -Format 'yyyy-MM-dd HH:mm')")

$text = $sb.ToString()
$sizeMB = [System.Text.Encoding]::UTF8.GetByteCount($text) / 1MB

if ($sizeMB -le $MaxPartMB) {
    [System.IO.File]::WriteAllText($OutFile, $text, [System.Text.UTF8Encoding]::new($true))
    Write-Host ("Saved: {0} ({1} MB, {2} files)" -f $OutFile, [math]::Round($sizeMB,2), $files.Count) -ForegroundColor Green
} else {
    # Режем по частям по границам файлов
    $parts = [math]::Ceiling($sizeMB / $MaxPartMB)
    $partSize = [math]::Ceiling($files.Count / $parts)
    for ($p = 0; $p -lt $parts; $p++) {
        $slice = $files[$([math]::Min($p*$partSize, $files.Count-1))..[math]::Min(($p+1)*$partSize-1, $files.Count-1)]
        $sbP = New-Object System.Text.StringBuilder
        foreach ($f in $slice) {
            $rel = $f.FullName.Substring($ProjectPath.Length + 1)
            [void]$sbP.AppendLine()
            [void]$sbP.AppendLine("========== FILE: $rel ==========")
            [void]$sbP.AppendLine([System.IO.File]::ReadAllText($f.FullName))
        }
        $out = $OutFile -replace '\.txt$', "_part$($p+1).txt"
        [System.IO.File]::WriteAllText($out, $sbP.ToString(), [System.Text.UTF8Encoding]::new($true))
        Write-Host ("Saved: {0}" -f $out) -ForegroundColor Green
    }
    Write-Host "Code split into $parts parts. Attach them all in one message (up to 5) or several messages."
}
