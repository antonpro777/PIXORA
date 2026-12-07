$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing
$size = 256
$bmp = New-Object System.Drawing.Bitmap($size, $size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$rect = New-Object System.Drawing.Rectangle(0,0,$size,$size)
$brush = New-Object System.Drawing.Drawing2D.LinearGradientBrush($rect,[System.Drawing.Color]::FromArgb(122,105,255),[System.Drawing.Color]::FromArgb(35,190,220),45)
$path = New-Object System.Drawing.Drawing2D.GraphicsPath
$r = 58
$path.AddArc(4,4,$r,$r,180,90); $path.AddArc(194,4,$r,$r,270,90)
$path.AddArc(194,194,$r,$r,0,90); $path.AddArc(4,194,$r,$r,90,90); $path.CloseFigure()
$g.FillPath($brush,$path)
$font = New-Object System.Drawing.Font("Segoe UI",178,[System.Drawing.FontStyle]::Bold,[System.Drawing.GraphicsUnit]::Pixel)
$g.DrawString("m",$font,[System.Drawing.Brushes]::White,35,22)
$png = Join-Path $PSScriptRoot "mengboost-icon.png"
$ico = Join-Path $PSScriptRoot "mengboost.ico"
$bmp.Save($png,[System.Drawing.Imaging.ImageFormat]::Png)
$pngBytes = [System.IO.File]::ReadAllBytes($png)
$stream = [System.IO.File]::Create($ico)
$writer = New-Object System.IO.BinaryWriter($stream)
$writer.Write([UInt16]0); $writer.Write([UInt16]1); $writer.Write([UInt16]1)
$writer.Write([Byte]0); $writer.Write([Byte]0); $writer.Write([Byte]0); $writer.Write([Byte]0)
$writer.Write([UInt16]1); $writer.Write([UInt16]32); $writer.Write([UInt32]$pngBytes.Length); $writer.Write([UInt32]22)
$writer.Write($pngBytes)
$writer.Close(); $stream.Close()
$g.Dispose(); $bmp.Dispose(); $font.Dispose(); $brush.Dispose(); $path.Dispose()
