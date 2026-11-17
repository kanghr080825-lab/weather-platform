# Convert a .pptx into slide PNG images + a PDF using the installed PowerPoint (COM automation).
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File convert_pptx.ps1 -Src <deck.pptx> -OutDir <dir> [-Width 1600]
# Output: <OutDir>\slide-001.png ..., <OutDir>\deck.pdf, <OutDir>\slides.json (slide titles, UTF-8)
# Never closes a PowerPoint the user already has open with other presentations.
param(
    [Parameter(Mandatory = $true)][string]$Src,
    [Parameter(Mandatory = $true)][string]$OutDir,
    [int]$Width = 1600
)
$ErrorActionPreference = "Stop"
$Src = (Resolve-Path -LiteralPath $Src).Path
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path

$app = $null; $pres = $null
try {
    $app = New-Object -ComObject PowerPoint.Application
    # Open(FileName, ReadOnly=-1, Untitled=0, WithWindow=0)
    $pres = $app.Presentations.Open($Src, -1, 0, 0)
    $ratio = $pres.PageSetup.SlideHeight / $pres.PageSetup.SlideWidth
    $height = [int][math]::Round($Width * $ratio)
    $titles = New-Object System.Collections.ArrayList
    foreach ($slide in $pres.Slides) {
        $n = $slide.SlideIndex
        $slide.Export((Join-Path $OutDir ("slide-{0:d3}.png" -f $n)), "PNG", $Width, $height)
        $title = ""
        try { if ($slide.Shapes.HasTitle -eq -1) { $title = $slide.Shapes.Title.TextFrame.TextRange.Text } } catch { $title = "" }
        if ($null -eq $title) { $title = "" }
        $title = ($title -replace "[\r\n\v]+", " ").Trim()
        [void]$titles.Add(@{ number = $n; title = $title })
    }
    try { $pres.SaveAs((Join-Path $OutDir "deck.pdf"), 32) } catch { Write-Output ("PDF export failed: " + $_.Exception.Message) }
    $json = ConvertTo-Json -InputObject @($titles) -Compress
    [System.IO.File]::WriteAllText((Join-Path $OutDir "slides.json"), $json, (New-Object System.Text.UTF8Encoding $false))
    Write-Output ("OK slides=" + $titles.Count + " size=" + $Width + "x" + $height)
}
finally {
    if ($pres) { try { $pres.Close() } catch {} ; [void][Runtime.InteropServices.Marshal]::ReleaseComObject($pres) }
    if ($app) {
        try { if ($app.Presentations.Count -eq 0) { $app.Quit() } } catch {}
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
    }
    [GC]::Collect()
}
