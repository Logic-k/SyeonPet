param(
  [Parameter(Mandatory=$true)][string]$Path,
  [string]$Language = "ko-KR"
)
$ErrorActionPreference = "Stop"
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics,ContentType=WindowsRuntime]

function Await([object]$WinRtTask, [Type]$ResultType) {
  $asTaskGeneric = [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 } |
    Select-Object -First 1
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait()
  return $netTask.Result
}

try {
  $fullPath = [System.IO.Path]::GetFullPath($Path)
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($fullPath)) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

  $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
  $lang = $null
  foreach ($item in $langs) {
    if ($item.LanguageTag -ieq $Language) { $lang = $item; break }
  }
  if ($null -eq $lang) {
    foreach ($item in $langs) {
      if ($item.LanguageTag.Split("-")[0] -ieq $Language.Split("-")[0]) { $lang = $item; break }
    }
  }
  if ($null -eq $lang) { throw "Requested OCR language is not installed: $Language" }
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
  if ($null -eq $engine) { throw "No OCR engine is available on this Windows installation." }

  $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  foreach ($line in $result.Lines) { Write-Output $line.Text }
} catch {
  $ex = $_.Exception
  while ($ex -is [System.AggregateException] -and $null -ne $ex.InnerException) {
    $ex = $ex.InnerException
  }
  $message = $ex.Message
  if ([string]::IsNullOrWhiteSpace($message)) { $message = "OCR failed." }
  [Console]::Error.WriteLine($message)
  exit 1
}
