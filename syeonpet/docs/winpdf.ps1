param(
  [Parameter(Mandatory=$true)][string]$Path,
  [string]$OutDir = "",
  [int]$First = 1,
  [int]$Count = 0,
  [int]$Short = 2000,
  [int]$MaxSide = 9000
)
# Renders PDF pages to PNG with the built-in Windows.Data.Pdf API.
# Prints "PAGES <total>", then "PAGE <n>" or "FAIL <n> <reason>" per page.
# With -Count 0 only the page total is printed.
$ErrorActionPreference = "Stop"
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFolder,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf,ContentType=WindowsRuntime]
$null = [Windows.Data.Pdf.PdfPageRenderOptions,Windows.Data.Pdf,ContentType=WindowsRuntime]

$extensions = [System.WindowsRuntimeSystemExtensions].GetMethods()
$asTaskGeneric = $extensions | Where-Object {
  $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 } | Select-Object -First 1
$asTaskAction = $extensions | Where-Object {
  $_.Name -eq 'AsTask' -and -not $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1

function Await([object]$WinRtTask, [Type]$ResultType) {
  $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
  $netTask.Wait()
  return $netTask.Result
}

function AwaitAction([object]$WinRtAction) {
  $netTask = $asTaskAction.Invoke($null, @($WinRtAction))
  $netTask.Wait()
}

function Reason([object]$Err) {
  $ex = $Err.Exception
  while ($null -ne $ex.InnerException -and ($ex -is [System.AggregateException] -or
         $ex -is [System.Management.Automation.MethodInvocationException])) {
    $ex = $ex.InnerException
  }
  $message = ($ex.Message -replace '\s+', ' ').Trim()
  if ([string]::IsNullOrWhiteSpace($message)) { $message = "PDF page render failed." }
  return $message
}

try {
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync([System.IO.Path]::GetFullPath($Path))) ([Windows.Storage.StorageFile])
  $pdf = Await ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
} catch {
  [Console]::Error.WriteLine((Reason $_))
  exit 1
}
$total = [int]$pdf.PageCount
Write-Output "PAGES $total"
if ($Count -le 0) { exit 0 }

try {
  $folder = Await ([Windows.Storage.StorageFolder]::GetFolderFromPathAsync([System.IO.Path]::GetFullPath($OutDir))) ([Windows.Storage.StorageFolder])
} catch {
  [Console]::Error.WriteLine((Reason $_))
  exit 1
}
function PngWidth([string]$File) {
  $fs = [System.IO.File]::OpenRead($File)
  try {
    $head = New-Object byte[] 24
    if ($fs.Read($head, 0, 24) -lt 24) { return 0 }
  } finally { $fs.Dispose() }
  return ([int]$head[16] -shl 24) -bor ([int]$head[17] -shl 16) -bor ([int]$head[18] -shl 8) -bor [int]$head[19]
}

function RenderPage([object]$Page, [string]$Name, [double]$W, [double]$H) {
  $options = [Windows.Data.Pdf.PdfPageRenderOptions]::new()
  $options.DestinationWidth = [uint32][Math]::Max(1, [Math]::Round($W))
  $options.DestinationHeight = [uint32][Math]::Max(1, [Math]::Round($H))
  $target = Await ($folder.CreateFileAsync($Name, [Windows.Storage.CreationCollisionOption]::ReplaceExisting)) ([Windows.Storage.StorageFile])
  $stream = Await ($target.OpenAsync([Windows.Storage.FileAccessMode]::ReadWrite)) ([Windows.Storage.Streams.IRandomAccessStream])
  try {
    AwaitAction ($Page.RenderToStreamAsync($stream, $options))
  } finally {
    $stream.Dispose()
  }
  return $target.Path
}

# On a scaled display WinRT multiplies the requested size by the display
# scale, so measure that once with a tiny render and divide it back out.
$dpiFactor = 1.0
try {
  $probePage = $pdf.GetPage([uint32]($First - 1))
  try {
    $probe = RenderPage $probePage "probe.png" 200 200
  } finally { $probePage.Dispose() }
  $probeWidth = PngWidth $probe
  Remove-Item -LiteralPath $probe -Force
  if ($probeWidth -gt 0) { $dpiFactor = [Math]::Max(1.0, $probeWidth / 200.0) }
} catch {
  $dpiFactor = 1.0
}

$last = [Math]::Min($total, $First + $Count - 1)
for ($n = $First; $n -le $last; $n++) {
  $page = $null
  try {
    $page = $pdf.GetPage([uint32]($n - 1))
    $w = [double]$page.Size.Width
    $h = [double]$page.Size.Height
    if ($w -le 0 -or $h -le 0) { throw "Page has no size." }
    $scale = $Short / [Math]::Min($w, $h)
    if ([Math]::Max($w, $h) * $scale -gt $MaxSide) { $scale = $MaxSide / [Math]::Max($w, $h) }
    $scale = $scale / $dpiFactor
    $null = RenderPage $page ("page-{0:D4}.png" -f $n) ($w * $scale) ($h * $scale)
    Write-Output "PAGE $n"
  } catch {
    Write-Output ("FAIL $n " + (Reason $_))
  } finally {
    if ($null -ne $page) { $page.Dispose() }
  }
}
exit 0
