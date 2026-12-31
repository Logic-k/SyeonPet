"""Zero-Admin Native Windows GUI Setup .exe Builder for SyeonPet.

Embeds the portable release ZIP into a standalone, native, zero-admin Windows GUI
installer compiled via the built-in Microsoft .NET Framework csc.exe.

Only a stable, self-consistent official ``SyeonPet-X.Y.Z-windows.zip`` is
accepted.  The archive is fully checked by :mod:`updater_core` and its file set
must be exactly the set produced by :func:`tools.build_release.collect_files`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSC_PATH = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from version import APP_VERSION
import updater_core
import tools.build_release as release_builder

DEFAULT_VERSION = APP_VERSION
_STABLE_VERSION_RE = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")

CS_TEMPLATE = r"""using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace SyeonPetInstaller {
    public static class Program {
        [STAThread]
        public static int Main(string[] args) {
            bool silent = false;
            string targetDir = null;
            string desktopDir = null;
            string startMenuDir = null;
            bool noLaunch = false;
            bool noRegistry = false;
            bool allowDowngrade = false;

            for (int i = 0; i < args.Length; i++) {
                string arg = args[i].ToLowerInvariant();
                if (arg == "--silent" || arg == "/silent" || arg == "/s" || arg == "-s") {
                    silent = true;
                } else if ((arg == "--target-dir" || arg == "-t") && i + 1 < args.Length) {
                    targetDir = args[++i];
                } else if (arg == "--desktop-dir" && i + 1 < args.Length) {
                    desktopDir = args[++i];
                } else if (arg == "--startmenu-dir" && i + 1 < args.Length) {
                    startMenuDir = args[++i];
                } else if (arg == "--no-launch") {
                    noLaunch = true;
                } else if (arg == "--no-registry") {
                    noRegistry = true;
                } else if (arg == "--allow-downgrade") {
                    allowDowngrade = true;
                }
            }

            if (string.IsNullOrEmpty(targetDir)) {
                string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                targetDir = Path.Combine(localApp, "Programs", "SyeonPet");
            }
            if (string.IsNullOrEmpty(desktopDir)) {
                desktopDir = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            }
            if (string.IsNullOrEmpty(startMenuDir)) {
                string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
                startMenuDir = Path.Combine(appData, "Microsoft", "Windows", "Start Menu", "Programs");
            }

            if (silent) {
                try {
                    return InstallerEngine.PerformInstall(targetDir, desktopDir, startMenuDir,
                        true, true, !noLaunch, allowDowngrade, null);
                } catch (Exception ex) {
                    Console.Error.WriteLine("Installation error: " + ex.Message);
                    return 1;
                }
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var form = new SetupForm(targetDir, desktopDir, startMenuDir, noLaunch)) {
                Application.Run(form);
                return form.ExitCode;
            }
        }
    }

    public sealed class TargetInfo {
        public bool Exists;
        public byte[] ConfigBytes;
        public string Version;
        public HashSet<string> OwnedFiles = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    }

    public static class InstallerEngine {
        private const string EmbeddedVersion = "__VERSION__";
        private const string UninstallCmdName = "션_삭제하기.cmd";
        private const string UninstallPs1Name = "SyeonPet-Uninstall.ps1";
        private const string UninstallJsonName = "SyeonPet-uninstall.json";
        private static readonly string[] ReservedNames = new string[] {
            "CON", "PRN", "AUX", "NUL",
            "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
            "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"
        };

        private const string UninstallPs1 = @"$ErrorActionPreference = 'Stop'
$target = $PSScriptRoot
$configPath = Join-Path $target 'SyeonPet-uninstall.json'
$expectedConfigHash = '__UNINSTALL_JSON_SHA256__'
$reserved = @('CON','PRN','AUX','NUL','COM1','COM2','COM3','COM4','COM5','COM6','COM7','COM8','COM9','LPT1','LPT2','LPT3','LPT4','LPT5','LPT6','LPT7','LPT8','LPT9')

function Test-SafeRelative([string]$name) {
    if ([string]::IsNullOrEmpty($name) -or $name.Length -gt 512) { return $false }
    if ($name.Contains('\') -or $name.Contains(':') -or $name.StartsWith('/')) { return $false }
    foreach ($part in $name.Split('/')) {
        if ([string]::IsNullOrEmpty($part) -or $part -eq '.' -or $part -eq '..') { return $false }
        if ($part.EndsWith('.') -or $part.EndsWith(' ')) { return $false }
        foreach ($ch in $part.ToCharArray()) {
            $code = [int]$ch
            if ($code -lt 32 -or '<>""|?*'.Contains($ch)) { return $false }
        }
        $base = ($part.Split('.')[0]).ToUpperInvariant()
        if ($reserved -contains $base) { return $false }
    }
    return $true
}

function Get-SafeFullPath([string]$root, [string]$relative) {
    if (-not (Test-SafeRelative $relative)) { return $null }
    $rootFull = [IO.Path]::GetFullPath($root)
    $candidate = [IO.Path]::GetFullPath((Join-Path $rootFull ($relative.Replace('/', '\'))))
    $prefix = $rootFull.TrimEnd('\') + '\'
    if (-not $candidate.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { return $null }
    if (Test-HasReparsePoint $rootFull $relative) { return $null }
    return $candidate
}

function Test-HasReparsePoint([string]$rootFull, [string]$relative) {
    $rootPath = [IO.Path]::GetPathRoot($rootFull)
    if ([string]::IsNullOrEmpty($rootPath)) { return $true }
    $segments = @($rootFull.Substring($rootPath.Length).Split('\')) + @($relative.Split('/'))
    $current = $rootPath
    $checkCurrent = $true
    foreach ($segment in $segments) {
        if ($checkCurrent) {
            $checkCurrent = $false
            try {
                $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
            } catch {
                return $true
            }
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { return $true }
        }
        if ([string]::IsNullOrEmpty($segment)) { continue }
        $current = Join-Path $current $segment
        try {
            $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
        } catch [System.Management.Automation.ItemNotFoundException] {
            return $false
        } catch {
            return $true
        }
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { return $true }
    }
    return $false
}

function Test-SafeInstalledShortcut([string]$path, [string]$root, [string]$expectedDirectory) {
    if ([string]::IsNullOrEmpty($path) -or -not [IO.Path]::IsPathRooted($path)) { return $false }
    if ([string]::IsNullOrEmpty($expectedDirectory) -or -not [IO.Path]::IsPathRooted($expectedDirectory)) { return $false }
    try { $full = [IO.Path]::GetFullPath($path) } catch { return $false }
    try { $expectedDir = [IO.Path]::GetFullPath($expectedDirectory).TrimEnd('\') } catch { return $false }
    if (-not $full.EndsWith('.lnk', [StringComparison]::OrdinalIgnoreCase)) { return $false }
    $actualDir = [IO.Path]::GetDirectoryName($full)
    if ([string]::IsNullOrEmpty($actualDir)) { return $false }
    if (-not $actualDir.TrimEnd('\').Equals($expectedDir, [StringComparison]::OrdinalIgnoreCase)) { return $false }
    $rootPath = [IO.Path]::GetPathRoot($full)
    if ([string]::IsNullOrEmpty($rootPath)) { return $false }
    $current = $rootPath
    try {
        $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
    } catch {
        return $false
    }
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { return $false }
    foreach ($segment in $full.Substring($rootPath.Length).Split('\')) {
        if ([string]::IsNullOrEmpty($segment)) { continue }
        $current = Join-Path $current $segment
        try {
            $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
        } catch {
            return $false
        }
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { return $false }
    }
    if ($item.PSIsContainer) { return $false }
    $expectedSyeonPet = [IO.Path]::GetFullPath((Join-Path $root 'SyeonPet.exe'))
    $expectedPythonw = [IO.Path]::GetFullPath((Join-Path $root 'pythonw.exe'))
    $shell = $null
    $link = $null
    $targetPath = $null
    try {
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut($full)
        $targetPath = [string]$link.TargetPath
    } catch {
        return $false
    } finally {
        if ($null -ne $link) { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
        if ($null -ne $shell) { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell) }
    }
    if ([string]::IsNullOrEmpty($targetPath)) { return $false }
    try { $targetFull = [IO.Path]::GetFullPath($targetPath) } catch { return $false }
    return (($targetFull -ieq $expectedSyeonPet) -or ($targetFull -ieq $expectedPythonw))
}

function Remove-OwnedShortcut([string]$path, [string]$root, [string]$expectedDirectory) {
    if (Test-SafeInstalledShortcut $path $root $expectedDirectory) {
        try { Remove-Item -LiteralPath $path -Force -ErrorAction Stop } catch { }
    }
}

function Stop-InstalledProcesses([string]$root) {
    $prefix = [IO.Path]::GetFullPath($root).TrimEnd('\') + '\'
    $found = @()
    foreach ($name in @('SyeonPet', 'pythonw')) {
        foreach ($process in [Diagnostics.Process]::GetProcessesByName($name)) {
            $path = $null
            try { $path = $process.MainModule.FileName } catch { }
            if ($path) {
                try {
                    $full = [IO.Path]::GetFullPath($path)
                    if ($full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
                        $found += $process
                        continue
                    }
                } catch { }
            }
            $process.Dispose()
        }
    }
    if ($found.Count -eq 0) { return $true }
    foreach ($process in $found) {
        try { if ($process.MainWindowHandle -ne [IntPtr]::Zero) { [void]$process.CloseMainWindow() } } catch { }
    }
    $deadline = [DateTime]::UtcNow.AddSeconds(6)
    do {
        $alive = $false
        foreach ($process in $found) {
            try { if (-not $process.HasExited) { $alive = $true; break } } catch { }
        }
        if (-not $alive) {
            foreach ($process in $found) { $process.Dispose() }
            return $true
        }
        Start-Sleep -Milliseconds 200
    } while ([DateTime]::UtcNow -lt $deadline)
    foreach ($process in $found) { $process.Dispose() }
    return $false
}

if (-not (Test-Path -LiteralPath $configPath -PathType Leaf)) {
    Write-Host 'SyeonPet removal information is missing. No files were removed.'
    exit 2
}
$actualConfigHash = $null
try { $actualConfigHash = (Get-FileHash -LiteralPath $configPath -Algorithm SHA256).Hash.ToLowerInvariant() } catch { }
if ($actualConfigHash -ne $expectedConfigHash) {
    Write-Host 'SyeonPet removal information failed its integrity check. No files were removed.'
    exit 2
}
if (-not (Stop-InstalledProcesses $target)) {
    Write-Host 'SyeonPet is still running from this folder. Close it and run the uninstaller again. No files were removed.'
    exit 3
}

try {
    $config = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
} catch {
    Write-Host 'SyeonPet removal information could not be read. No files were removed.'
    exit 2
}

$files = @()
if ($config.files -ne $null) { $files = @($config.files) }
foreach ($relative in $files) {
    $path = Get-SafeFullPath $target ([string]$relative)
    if ($null -eq $path) { continue }
    try {
        $item = Get-Item -LiteralPath $path -Force -ErrorAction Stop
        if ($item.PSIsContainer) { continue }
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { continue }
        Remove-Item -LiteralPath $path -Force -ErrorAction Stop
    } catch { }
}

Remove-OwnedShortcut ([string]$config.desktop_shortcut) $target ([string]$config.desktop_dir)
Remove-OwnedShortcut ([string]$config.start_shortcut) $target ([string]$config.start_dir)

$runKeyPath = $env:SYEONPET_UNINSTALL_RUN_KEY
if ([string]::IsNullOrEmpty($runKeyPath)) {
    $runKeyPath = 'Software\Microsoft\Windows\CurrentVersion\Run'
}
try {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($runKeyPath, $true)
    if ($key -ne $null) {
        $value = $key.GetValue('SyeonPet', $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        $expanded = [Environment]::ExpandEnvironmentVariables([string]$value).Trim()
        $prefix = [IO.Path]::GetFullPath($target).TrimEnd('\') + '\'
        if ($expanded.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -or
            $expanded.StartsWith('""' + $prefix, [StringComparison]::OrdinalIgnoreCase)) {
            $key.DeleteValue('SyeonPet', $false)
        }
        $key.Close()
    }
} catch { }

Write-Host 'SyeonPet program files were removed. Personal gallery, saved credentials, and update data were kept.'
exit 0
";

        private static string UninstallCmd {
            get {
                return "@echo off\r\n" +
                       "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"%~dp0SyeonPet-Uninstall.ps1\"\r\n" +
                       "if errorlevel 1 exit /b %ERRORLEVEL%\r\n" +
                       "del /f /q \"%~dp0SyeonPet-uninstall.json\" >nul 2>&1\r\n" +
                       "del /f /q \"%~dp0SyeonPet-Uninstall.ps1\" >nul 2>&1\r\n" +
                       "exit /b 0\r\n";
            }
        }

        public static int PerformInstall(
            string targetDir,
            string desktopDir,
            string startMenuDir,
            bool makeDesktop,
            bool makeStartMenu,
            bool launchAfter,
            bool allowDowngrade,
            Action<int, string> progressCallback
        ) {
            string target = NormalizeTarget(targetDir);
            if (progressCallback != null) progressCallback(2, "설치 대상 확인 중...");
            TargetInfo old = InspectTarget(target);
            if (old.Version != null && CompareStable(EmbeddedVersion, old.Version) < 0 && !allowDowngrade) {
                throw new InvalidOperationException(
                    "현재 설치된 버전(" + old.Version + ")이 설치 파일(" + EmbeddedVersion +
                    ")보다 최신입니다. 다운그레이드하려면 --allow-downgrade 옵션을 명시하세요.");
            }

            if (progressCallback != null) progressCallback(5, "실행 중인 션 확인 중...");
            EnsureTargetProcessesStopped(target);

            string parent = Path.GetDirectoryName(target);
            if (string.IsNullOrEmpty(parent)) {
                throw new InvalidOperationException("설치 대상 폴더를 확인할 수 없습니다.");
            }
            string leaf = Path.GetFileName(target);
            string staging = Path.Combine(parent, "." + leaf + ".staging-" + Guid.NewGuid().ToString("N"));
            string backup = Path.Combine(parent, "." + leaf + ".backup-" + Guid.NewGuid().ToString("N"));
            bool targetMoved = false;
            bool installed = false;
            try {
                Directory.CreateDirectory(parent);
                Directory.CreateDirectory(staging);
                Dictionary<string, object> manifest;
                HashSet<string> newFiles;
                ExtractPayload(staging, progressCallback, out manifest, out newFiles);

                if (old.ConfigBytes != null) {
                    File.WriteAllBytes(Path.Combine(staging, "config.json"), old.ConfigBytes);
                }
                CopyUserEntries(target, staging, old, newFiles);
                WriteUninstallArtifacts(staging, desktopDir, startMenuDir, newFiles,
                                       makeDesktop, makeStartMenu);

                if (Directory.Exists(target)) {
                    Directory.Move(target, backup);
                    targetMoved = true;
                }
                Directory.Move(staging, target);
                installed = true;
                if (targetMoved) {
                    DeleteDirectoryQuiet(backup);
                }
            } catch {
                if (installed && Directory.Exists(target)) {
                    try { Directory.Delete(target, true); } catch { }
                }
                if (targetMoved && Directory.Exists(backup) && !Directory.Exists(target)) {
                    Directory.Move(backup, target);
                    targetMoved = false;
                }
                throw;
            } finally {
                if (Directory.Exists(staging)) {
                    DeleteDirectoryQuiet(staging);
                }
            }

            if (progressCallback != null) progressCallback(94, "바로가기 생성 중...");

            string targetExe = Path.Combine(target, "SyeonPet.exe");
            if (!File.Exists(targetExe)) {
                targetExe = Path.Combine(target, "pythonw.exe");
            }
            string iconPath = Path.Combine(target, "assets", "icon.ico");
            string desktopLnk = Path.Combine(desktopDir, "션 데스크탑 펫.lnk");
            string startLnk = Path.Combine(startMenuDir, "션 데스크탑 펫.lnk");

            if (makeDesktop && Directory.Exists(desktopDir)) {
                CreateLnk(desktopLnk, targetExe, target, iconPath, "션 데스크탑 펫 (Syeon Desktop Pet)");
            }
            if (makeStartMenu && Directory.Exists(startMenuDir)) {
                CreateLnk(startLnk, targetExe, target, iconPath, "션 데스크탑 펫 (Syeon Desktop Pet)");
            }

            if (progressCallback != null) progressCallback(100, "설치 완료!");

            if (launchAfter && File.Exists(targetExe)) {
                try {
                    Process.Start(new ProcessStartInfo(targetExe) { WorkingDirectory = target });
                } catch { }
            }

            return 0;
        }

        private static string NormalizeTarget(string targetDir) {
            if (string.IsNullOrWhiteSpace(targetDir)) {
                throw new InvalidOperationException("설치 대상 폴더가 비어 있습니다.");
            }
            string target = Path.GetFullPath(targetDir);
            string root = Path.GetPathRoot(target);
            if (string.Equals(target.TrimEnd('\\', '/'), root.TrimEnd('\\', '/'), StringComparison.OrdinalIgnoreCase)) {
                throw new InvalidOperationException("드라이브 루트에는 설치할 수 없습니다.");
            }
            EnsureNoReparsePointFromRoot(target);
            return target;
        }

        private static void EnsureNoReparsePointFromRoot(string path) {
            string full = Path.GetFullPath(path);
            string root = Path.GetPathRoot(full);
            if (string.IsNullOrEmpty(root)) {
                throw new InvalidOperationException("설치 대상 경로를 확인할 수 없습니다.");
            }
            FileAttributes attributes;
            string current = root;
            if (TryGetAttributes(current, out attributes) &&
                (attributes & FileAttributes.ReparsePoint) != 0) {
                throw new InvalidOperationException(
                    "설치 대상 경로에 링크가 포함되어 있습니다. 링크가 아닌 실제 폴더를 선택해 주세요.");
            }
            string remainder = full.Substring(root.Length);
            foreach (string segment in remainder.Split(
                new char[] { '\\', '/' }, StringSplitOptions.RemoveEmptyEntries)) {
                current = Path.Combine(current, segment);
                if (!TryGetAttributes(current, out attributes)) {
                    break;
                }
                if ((attributes & FileAttributes.ReparsePoint) != 0) {
                    throw new InvalidOperationException(
                        "설치 대상 경로에 링크가 포함되어 있습니다. 링크가 아닌 실제 폴더를 선택해 주세요.");
                }
            }
        }

        private static bool TryGetAttributes(string path, out FileAttributes attributes) {
            try {
                attributes = File.GetAttributes(path);
                return true;
            } catch (FileNotFoundException) {
                attributes = default(FileAttributes);
                return false;
            } catch (DirectoryNotFoundException) {
                attributes = default(FileAttributes);
                return false;
            }
        }

        private static TargetInfo InspectTarget(string target) {
            var info = new TargetInfo();
            if (File.Exists(target)) {
                throw new InvalidOperationException("설치 대상 경로가 파일입니다.");
            }
            EnsureNoReparsePointFromRoot(target);
            if (!Directory.Exists(target)) {
                return info;
            }
            info.Exists = true;
            string manifestPath = Path.Combine(target, "package-manifest.json");
            string exePath = Path.Combine(target, "SyeonPet.exe");
            string configPath = Path.Combine(target, "config.json");
            string[] entries = Directory.GetFileSystemEntries(target);
            bool recognized = File.Exists(manifestPath) && File.Exists(exePath);
            bool onlyConfig = entries.Length == 1 && File.Exists(configPath);
            if (entries.Length > 0 && !recognized && !onlyConfig) {
                throw new InvalidOperationException(
                    "설치 대상 폴더에 다른 파일이 있습니다. 비어 있는 폴더나 기존 션 설치 폴더만 선택해 주세요.");
            }
            if (File.Exists(configPath)) {
                info.ConfigBytes = File.ReadAllBytes(configPath);
            }
            if (recognized) {
                Dictionary<string, object> manifest = ReadManifestFile(manifestPath);
                info.Version = GetManifestVersion(manifest, true);
                info.OwnedFiles = GetManifestFiles(manifest, true);
                info.OwnedFiles.Add("package-manifest.json");
            }
            return info;
        }

        private static void EnsureTargetProcessesStopped(string target) {
            var matches = new List<Process>();
            try {
                int current = Process.GetCurrentProcess().Id;
                foreach (Process process in Process.GetProcesses()) {
                    bool keep = false;
                    try {
                        if (process.Id == current) {
                            continue;
                        }
                        string name = process.ProcessName;
                        if (!name.Equals("SyeonPet", StringComparison.OrdinalIgnoreCase) &&
                            !name.Equals("pythonw", StringComparison.OrdinalIgnoreCase)) {
                            continue;
                        }
                        string path;
                        try {
                            path = process.MainModule.FileName;
                        } catch {
                            continue;
                        }
                        if (!string.IsNullOrEmpty(path) && IsPathUnder(path, target)) {
                            matches.Add(process);
                            keep = true;
                        }
                    } catch {
                    } finally {
                        if (!keep) {
                            try { process.Dispose(); } catch { }
                        }
                    }
                }
                if (matches.Count == 0) {
                    return;
                }
                foreach (Process process in matches) {
                    try {
                        if (process.MainWindowHandle != IntPtr.Zero) {
                            process.CloseMainWindow();
                        }
                    } catch {
                    }
                }
                DateTime deadline = DateTime.UtcNow.AddSeconds(6);
                while (DateTime.UtcNow < deadline) {
                    bool alive = false;
                    foreach (Process process in matches) {
                        try {
                            if (!process.HasExited) {
                                alive = true;
                                break;
                            }
                        } catch {
                        }
                    }
                    if (!alive) {
                        return;
                    }
                    Thread.Sleep(200);
                }
                throw new InvalidOperationException(
                    "설치 폴더의 SyeonPet 또는 pythonw 프로세스가 아직 실행 중입니다. 종료한 뒤 다시 시도해 주세요. 파일은 변경되지 않았습니다.");
            } finally {
                foreach (Process process in matches) {
                    try { process.Dispose(); } catch { }
                }
            }
        }

        private static bool IsPathUnder(string path, string directory) {
            string root = Path.GetFullPath(directory).TrimEnd('\\', '/');
            string candidate = Path.GetFullPath(path);
            return candidate.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
        }

        private static void ExtractPayload(
            string staging,
            Action<int, string> progressCallback,
            out Dictionary<string, object> manifest,
            out HashSet<string> files
        ) {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("SyeonPetPayload.zip")) {
                if (stream == null) {
                    throw new InvalidOperationException("Embedded resource SyeonPetPayload.zip not found.");
                }
                using (ZipArchive archive = new ZipArchive(stream, ZipArchiveMode.Read)) {
                    manifest = ReadManifestFromArchive(archive);
                    string version = GetManifestVersion(manifest, true);
                    if (!string.Equals(version, EmbeddedVersion, StringComparison.Ordinal)) {
                        throw new InvalidOperationException("설치 파일의 버전 정보가 일치하지 않습니다.");
                    }
                    files = GetManifestFiles(manifest, true);
                    files.Add("package-manifest.json");

                    var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                    foreach (ZipArchiveEntry entry in archive.Entries) {
                        bool directory = entry.FullName.EndsWith("/", StringComparison.Ordinal);
                        string name = directory
                            ? entry.FullName.Substring(0, entry.FullName.Length - 1)
                            : entry.FullName;
                        if (!IsSafeRelative(name) || !seen.Add(name)) {
                            throw new InvalidOperationException("설치 압축 파일에 잘못된 경로가 있습니다.");
                        }
                        if (directory || !files.Contains(name)) {
                            throw new InvalidOperationException("설치 압축 파일에 예상하지 못한 항목이 있습니다.");
                        }
                    }

                    int total = archive.Entries.Count;
                    int index = 0;
                    foreach (ZipArchiveEntry entry in archive.Entries) {
                        index++;
                        if (progressCallback != null && total > 0) {
                            int pct = 10 + (int)((index * 75.0) / total);
                            progressCallback(pct, "파일 복사 중: " + entry.Name);
                        }
                        string destination = SafeDestination(staging, entry.FullName);
                        string parent = Path.GetDirectoryName(destination);
                        if (!Directory.Exists(parent)) {
                            Directory.CreateDirectory(parent);
                        }
                        using (Stream entryStream = entry.Open())
                        using (FileStream output = new FileStream(
                            destination, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                            entryStream.CopyTo(output);
                        }
                    }
                }
            }
        }

        private static string SafeDestination(string root, string relative) {
            string rootFull = Path.GetFullPath(root);
            string destination = Path.GetFullPath(Path.Combine(
                rootFull, relative.Replace('/', Path.DirectorySeparatorChar)));
            if (!destination.StartsWith(rootFull + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) {
                throw new InvalidOperationException("설치 경로가 대상 폴더를 벗어납니다.");
            }
            return destination;
        }

        private static void CopyUserEntries(
            string target,
            string staging,
            TargetInfo old,
            HashSet<string> newFiles
        ) {
            if (!old.Exists) {
                return;
            }
            CopyUserDirectory(target, target, staging, old, newFiles);
        }

        private static void CopyUserDirectory(
            string root,
            string current,
            string staging,
            TargetInfo old,
            HashSet<string> newFiles
        ) {
            foreach (string directory in Directory.GetDirectories(current)) {
                DirectoryInfo info;
                try {
                    info = new DirectoryInfo(directory);
                    if ((info.Attributes & FileAttributes.ReparsePoint) != 0) {
                        continue;
                    }
                } catch {
                    continue;
                }
                string relative = RelativeName(root, directory);
                if (relative == null || !IsSafeRelative(relative)) {
                    continue;
                }
                // Directories are created on demand when a user file is
                // copied, so legacy-only directories do not survive.
                if (newFiles.Contains(relative)) {
                    throw new IOException("기존 폴더와 새 설치 파일 경로가 충돌합니다: " + relative);
                }
                CopyUserDirectory(root, directory, staging, old, newFiles);
            }
            foreach (string file in Directory.GetFiles(current)) {
                string relative = RelativeName(root, file);
                if (relative == null || !IsSafeRelative(relative)) {
                    continue;
                }
                if (relative.Equals("config.json", StringComparison.OrdinalIgnoreCase) ||
                    old.OwnedFiles.Contains(relative)) {
                    continue;
                }
                try {
                    if ((File.GetAttributes(file) & FileAttributes.ReparsePoint) != 0) {
                        continue;
                    }
                } catch {
                    throw new IOException("사용자 파일을 보존하지 못했습니다: " + relative);
                }
                if (newFiles.Contains(relative)) {
                    throw new IOException("사용자 파일과 새 설치 파일 경로가 충돌합니다: " + relative);
                }
                try {
                    string destination = SafeDestination(staging, relative);
                    string parent = Path.GetDirectoryName(destination);
                    if (!Directory.Exists(parent)) {
                        Directory.CreateDirectory(parent);
                    }
                    File.Copy(file, destination, false);
                } catch {
                    throw new IOException("사용자 파일을 보존하지 못했습니다: " + relative);
                }
            }
        }

        private static string RelativeName(string root, string path) {
            string rootFull = Path.GetFullPath(root).TrimEnd('\\', '/');
            string full = Path.GetFullPath(path);
            if (!full.StartsWith(rootFull + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) {
                return null;
            }
            return full.Substring(rootFull.Length + 1).Replace('\\', '/');
        }

        private static void WriteUninstallArtifacts(
            string staging,
            string desktopDir,
            string startMenuDir,
            HashSet<string> files,
            bool makeDesktop,
            bool makeStartMenu
        ) {
            var owned = new List<string>(files);
            owned.Sort(StringComparer.Ordinal);
            bool desktopEnabled = makeDesktop && Directory.Exists(desktopDir);
            bool startEnabled = makeStartMenu && Directory.Exists(startMenuDir);
            var config = new Dictionary<string, object>();
            config["files"] = owned;
            config["desktop_dir"] = desktopEnabled ? Path.GetFullPath(desktopDir) : "";
            config["start_dir"] = startEnabled ? Path.GetFullPath(startMenuDir) : "";
            config["desktop_shortcut"] = desktopEnabled
                ? Path.Combine(desktopDir, "션 데스크탑 펫.lnk") : "";
            config["start_shortcut"] = startEnabled
                ? Path.Combine(startMenuDir, "션 데스크탑 펫.lnk") : "";
            string json = new JavaScriptSerializer { MaxJsonLength = 4000000 }.Serialize(config);
            byte[] jsonBytes = new UTF8Encoding(false).GetBytes(AsciiJson(json));
            string configHash;
            using (SHA256 sha = SHA256.Create()) {
                configHash = BitConverter.ToString(sha.ComputeHash(jsonBytes))
                    .Replace("-", "").ToLowerInvariant();
            }
            string uninstallScript = UninstallPs1.Replace(
                "__UNINSTALL_JSON_SHA256__", configHash);
            File.WriteAllBytes(Path.Combine(staging, UninstallJsonName), jsonBytes);
            File.WriteAllText(Path.Combine(staging, UninstallPs1Name), uninstallScript, Encoding.ASCII);
            File.WriteAllText(Path.Combine(staging, UninstallCmdName), UninstallCmd, Encoding.ASCII);
        }

        private static string AsciiJson(string json) {
            var builder = new StringBuilder(json.Length + 16);
            foreach (char ch in json) {
                if (ch < 128) {
                    builder.Append(ch);
                } else {
                    builder.Append("\\u");
                    builder.Append(((int)ch).ToString("x4"));
                }
            }
            return builder.ToString();
        }

        private static Dictionary<string, object> ReadManifestFromArchive(ZipArchive archive) {
            ZipArchiveEntry found = null;
            foreach (ZipArchiveEntry entry in archive.Entries) {
                if (entry.FullName == "package-manifest.json") {
                    if (found != null) {
                        throw new InvalidOperationException("설치 압축 파일의 패키지 정보가 중복되었습니다.");
                    }
                    found = entry;
                }
            }
            if (found == null || found.Length > 1024 * 1024) {
                throw new InvalidOperationException("설치 압축 파일의 패키지 정보를 확인할 수 없습니다.");
            }
            using (StreamReader reader = new StreamReader(found.Open(), Encoding.UTF8, true)) {
                return ParseJson(reader.ReadToEnd());
            }
        }

        private static Dictionary<string, object> ReadManifestFile(string path) {
            var info = new FileInfo(path);
            if (info.Length > 1024 * 1024) {
                throw new InvalidOperationException("기존 설치의 패키지 정보가 너무 큽니다.");
            }
            return ParseJson(File.ReadAllText(path, Encoding.UTF8));
        }

        private static Dictionary<string, object> ParseJson(string text) {
            object value = new JavaScriptSerializer {
                MaxJsonLength = 4000000,
                RecursionLimit = 64
            }.DeserializeObject(text);
            var result = value as Dictionary<string, object>;
            if (result == null) {
                throw new InvalidOperationException("패키지 정보 형식이 올바르지 않습니다.");
            }
            return result;
        }

        private static string GetManifestVersion(Dictionary<string, object> manifest, bool required) {
            object value;
            if (!manifest.TryGetValue("version", out value) || !(value is string)) {
                if (required) {
                    throw new InvalidOperationException("패키지 버전 정보가 없습니다.");
                }
                return null;
            }
            string version = (string)value;
            long major, minor, patch;
            if (!TryParseStable(version, out major, out minor, out patch)) {
                if (required) {
                    throw new InvalidOperationException("안정 버전(X.Y.Z)만 설치할 수 있습니다.");
                }
                return null;
            }
            return version;
        }

        private static HashSet<string> GetManifestFiles(Dictionary<string, object> manifest, bool required) {
            var result = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            object value;
            if (!manifest.TryGetValue("files", out value) || !(value is Dictionary<string, object>)) {
                if (required) {
                    throw new InvalidOperationException("패키지 파일 목록이 없습니다.");
                }
                return result;
            }
            foreach (KeyValuePair<string, object> item in (Dictionary<string, object>)value) {
                if (!IsSafeRelative(item.Key)) {
                    if (required) {
                        throw new InvalidOperationException("패키지 파일 목록에 잘못된 경로가 있습니다.");
                    }
                    continue;
                }
                result.Add(item.Key);
            }
            return result;
        }

        private static bool TryParseStable(
            string value,
            out long major,
            out long minor,
            out long patch
        ) {
            major = minor = patch = 0;
            if (string.IsNullOrEmpty(value) || value.Length > 64) {
                return false;
            }
            Match match = Regex.Match(value, "^(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\z");
            if (!match.Success) {
                return false;
            }
            return long.TryParse(match.Groups[1].Value, out major) &&
                   long.TryParse(match.Groups[2].Value, out minor) &&
                   long.TryParse(match.Groups[3].Value, out patch);
        }

        private static int CompareStable(string left, string right) {
            long lmajor, lminor, lpatch, rmajor, rminor, rpatch;
            if (!TryParseStable(left, out lmajor, out lminor, out lpatch) ||
                !TryParseStable(right, out rmajor, out rminor, out rpatch)) {
                return 0;
            }
            if (lmajor != rmajor) return lmajor < rmajor ? -1 : 1;
            if (lminor != rminor) return lminor < rminor ? -1 : 1;
            if (lpatch != rpatch) return lpatch < lpatch ? -1 : 1;
            return 0;
        }

        private static bool IsSafeRelative(string name) {
            if (string.IsNullOrEmpty(name) || name.Length > 512) {
                return false;
            }
            if (name.IndexOf('\\') >= 0 || name.IndexOf(':') >= 0 || name.StartsWith("/", StringComparison.Ordinal)) {
                return false;
            }
            string[] parts = name.Split('/');
            foreach (string part in parts) {
                if (part.Length == 0 || part == "." || part == ".." ||
                    part.EndsWith(".", StringComparison.Ordinal) ||
                    part.EndsWith(" ", StringComparison.Ordinal)) {
                    return false;
                }
                foreach (char ch in part) {
                    if (ch < 32 || "<>\"|?*".IndexOf(ch) >= 0) {
                        return false;
                    }
                }
                string baseName = part.Split('.')[0].ToUpperInvariant();
                foreach (string reserved in ReservedNames) {
                    if (baseName == reserved) {
                        return false;
                    }
                }
            }
            return true;
        }

        private static void DeleteDirectoryQuiet(string path) {
            try {
                if (Directory.Exists(path)) {
                    Directory.Delete(path, true);
                }
            } catch {
            }
        }

        public static void CreateLnk(string lnkPath, string targetPath, string workDir, string iconPath, string desc) {
            try {
                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return;
                object shell = Activator.CreateInstance(shellType);
                object sc = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
                Type scType = sc.GetType();
                scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, sc, new object[] { targetPath });
                scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, sc, new object[] { workDir });
                if (!string.IsNullOrEmpty(iconPath) && File.Exists(iconPath)) {
                    scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, sc, new object[] { iconPath });
                }
                if (!string.IsNullOrEmpty(desc)) {
                    scType.InvokeMember("Description", BindingFlags.SetProperty, null, sc, new object[] { desc });
                }
                scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, sc, null);
            } catch { }
        }
    }

    public class SetupForm : Form {
        public int ExitCode = 0;
        private string _targetDir;
        private string _desktopDir;
        private string _startMenuDir;
        private bool _noLaunch;

        private ProgressBar _progressBar;
        private Label _statusLabel;
        private Button _btnInstall;
        private Button _btnClose;
        private CheckBox _chkDesktop;
        private CheckBox _chkStartMenu;
        private CheckBox _chkLaunch;
        private TextBox _txtDir;

        public SetupForm(string targetDir, string desktopDir, string startMenuDir, bool noLaunch) {
            _targetDir = targetDir;
            _desktopDir = desktopDir;
            _startMenuDir = startMenuDir;
            _noLaunch = noLaunch;

            Text = "🌱 션 데스크탑 비서 v__VERSION__ 간편 설치";
            Width = 530;
            Height = 440;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            Font = new Font("Malgun Gothic", 9.5f, FontStyle.Regular);
            BackColor = Color.FromArgb(248, 250, 252);

            // Header Banner
            var header = new Panel {
                Dock = DockStyle.Top,
                Height = 78,
                BackColor = Color.FromArgb(224, 242, 254)
            };
            var title = new Label {
                Text = "🌱 션 데스크탑 비서 v__VERSION__",
                Font = new Font("Malgun Gothic", 12.5f, FontStyle.Bold),
                ForeColor = Color.FromArgb(15, 23, 42),
                Location = new Point(18, 14),
                AutoSize = true
            };
            var subtitle = new Label {
                Text = "바탕화면에서 만나는 귀여운 AI 비서 션을 간편하게 설치합니다 (관리자 권한 불필요).",
                Font = new Font("Malgun Gothic", 9.0f, FontStyle.Regular),
                ForeColor = Color.FromArgb(51, 65, 85),
                Location = new Point(19, 44),
                AutoSize = true
            };
            header.Controls.Add(title);
            header.Controls.Add(subtitle);
            Controls.Add(header);

            // Main Controls Panel
            int y = 92;
            var lblDir = new Label {
                Text = "설치 폴더:",
                Location = new Point(20, y),
                AutoSize = true
            };
            Controls.Add(lblDir);

            y += 24;
            _txtDir = new TextBox {
                Text = _targetDir,
                Location = new Point(20, y),
                Width = 475,
                ReadOnly = true,
                BackColor = Color.White
            };
            Controls.Add(_txtDir);

            y += 36;
            _chkDesktop = new CheckBox {
                Text = "바탕화면에 '션 데스크탑 펫' 바로가기 만들기",
                Location = new Point(22, y),
                AutoSize = true,
                Checked = true
            };
            Controls.Add(_chkDesktop);

            y += 26;
            _chkStartMenu = new CheckBox {
                Text = "시작 메뉴에 등록하기",
                Location = new Point(22, y),
                AutoSize = true,
                Checked = true
            };
            Controls.Add(_chkStartMenu);

            y += 26;
            _chkLaunch = new CheckBox {
                Text = "설치 완료 후 바로 션 만나기",
                Location = new Point(22, y),
                AutoSize = true,
                Checked = !_noLaunch
            };
            Controls.Add(_chkLaunch);

            y += 34;
            _progressBar = new ProgressBar {
                Location = new Point(20, y),
                Width = 475,
                Height = 22,
                Minimum = 0,
                Maximum = 100,
                Value = 0
            };
            Controls.Add(_progressBar);

            y += 26;
            _statusLabel = new Label {
                Text = "준비 완료. [설치 시작] 버튼을 눌러주세요.",
                Location = new Point(20, y),
                Width = 475,
                ForeColor = Color.FromArgb(71, 85, 105)
            };
            Controls.Add(_statusLabel);

            // Buttons
            _btnInstall = new Button {
                Text = "설치 시작",
                Location = new Point(300, 350),
                Width = 100,
                Height = 34,
                BackColor = Color.FromArgb(25, 91, 131),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat,
                Font = new Font("Malgun Gothic", 9.5f, FontStyle.Bold)
            };
            _btnInstall.Click += OnInstallClick;
            Controls.Add(_btnInstall);

            _btnClose = new Button {
                Text = "닫기",
                Location = new Point(410, 350),
                Width = 85,
                Height = 34,
                BackColor = Color.FromArgb(241, 245, 249),
                ForeColor = Color.FromArgb(15, 23, 42),
                FlatStyle = FlatStyle.Flat
            };
            _btnClose.Click += (s, e) => Close();
            Controls.Add(_btnClose);
        }

        private void OnInstallClick(object sender, EventArgs e) {
            if (_btnInstall.Text == "완료") {
                Close();
                return;
            }

            _btnInstall.Enabled = false;
            _btnClose.Enabled = false;
            _chkDesktop.Enabled = false;
            _chkStartMenu.Enabled = false;
            _chkLaunch.Enabled = false;

            ThreadPool.QueueUserWorkItem(_ => {
                try {
                    InstallerEngine.PerformInstall(
                        _targetDir,
                        _desktopDir,
                        _startMenuDir,
                        _chkDesktop.Checked,
                        _chkStartMenu.Checked,
                        _chkLaunch.Checked,
                        false,
                        (pct, msg) => {
                            Invoke((Action)(() => {
                                _progressBar.Value = Math.Min(100, Math.Max(0, pct));
                                _statusLabel.Text = msg;
                            }));
                        }
                    );
                    Invoke((Action)(() => {
                        _progressBar.Value = 100;
                        _statusLabel.Text = "설치가 완료되었습니다! 언제든 바탕화면의 션을 찾아주세요.";
                        _statusLabel.ForeColor = Color.FromArgb(22, 101, 52);
                        _btnInstall.Text = "완료";
                        _btnInstall.Enabled = true;
                        _btnClose.Enabled = true;
                    }));
                } catch (Exception ex) {
                    Invoke((Action)(() => {
                        _statusLabel.Text = "설치 중 오류 발생: " + ex.Message;
                        _statusLabel.ForeColor = Color.FromArgb(185, 28, 28);
                        _btnInstall.Enabled = true;
                        _btnClose.Enabled = true;
                        ExitCode = 1;
                    }));
                }
            });
        }
    }
}
"""


def _validate_version(version: str) -> str:
    if not isinstance(version, str) or len(version) > 32 or not _STABLE_VERSION_RE.fullmatch(version):
        raise ValueError(f"설치 버전은 안정 X.Y.Z 형식이어야 합니다: {version!r}")
    return version


def _official_zip_name(version: str) -> str:
    return f"SyeonPet-{version}-windows.zip"


def _expected_archive_names() -> set[str]:
    names = set(release_builder.collect_files(ROOT))
    names.update(("사용안내.txt", "package-manifest.json"))
    return names


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rva_to_offset(rva: int, sections: list[tuple[int, int, int, int]]) -> int:
    for virtual_address, virtual_size, raw_size, raw_pointer in sections:
        if virtual_address <= rva < virtual_address + max(virtual_size, raw_size):
            return raw_pointer + rva - virtual_address
    raise ValueError("설치기 PE 주소를 파일 위치로 바꿀 수 없습니다.")


def _canonicalize_setup_exe(path: Path) -> None:
    """Make the legacy csc output byte-reproducible without /deterministic.

    The .NET Framework 4 compiler does not support /deterministic. Its only
    varying output for identical inputs is the PE timestamp and the module
    MVID. Zero the timestamp, derive the MVID from the resulting module bytes,
    and write the canonical image back before publishing it.
    """
    data = bytearray(path.read_bytes())
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError("설치기 PE 형식이 올바르지 않습니다.")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if pe + 24 > len(data) or data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("설치기 PE 서명을 확인할 수 없습니다.")
    coff = pe + 4
    section_count = struct.unpack_from("<H", data, coff + 2)[0]
    optional_size = struct.unpack_from("<H", data, coff + 16)[0]
    optional = coff + 20
    if optional + optional_size > len(data):
        raise ValueError("설치기 PE 헤더가 올바르지 않습니다.")
    magic = struct.unpack_from("<H", data, optional)[0]
    if magic == 0x10B:
        directory = optional + 96
    elif magic == 0x20B:
        directory = optional + 112
    else:
        raise ValueError("설치기 PE 옵션 헤더를 확인할 수 없습니다.")
    cli_rva = struct.unpack_from("<I", data, directory + 14 * 8)[0]
    sections = []
    cursor = optional + optional_size
    for _ in range(section_count):
        if cursor + 40 > len(data):
            raise ValueError("설치기 PE 섹션이 올바르지 않습니다.")
        virtual_size, virtual_address, raw_size, raw_pointer = struct.unpack_from(
            "<IIII", data, cursor + 8)
        sections.append((virtual_address, virtual_size, raw_size, raw_pointer))
        cursor += 40
    cli = _rva_to_offset(cli_rva, sections)
    metadata_rva = struct.unpack_from("<I", data, cli + 8)[0]
    metadata = _rva_to_offset(metadata_rva, sections)
    if metadata + 20 > len(data) or struct.unpack_from("<I", data, metadata)[0] != 0x424A5342:
        raise ValueError("설치기 메타데이터를 확인할 수 없습니다.")
    version_length = struct.unpack_from("<I", data, metadata + 12)[0]
    cursor = metadata + 16 + version_length
    if cursor + 4 > len(data):
        raise ValueError("설치기 메타데이터 스트림을 확인할 수 없습니다.")
    stream_count = struct.unpack_from("<H", data, cursor + 2)[0]
    cursor += 4
    guid_offset = None
    for _ in range(stream_count):
        if cursor + 8 > len(data):
            raise ValueError("설치기 메타데이터 스트림 이름이 올바르지 않습니다.")
        offset, size = struct.unpack_from("<II", data, cursor)
        name_start = cursor + 8
        name_end = data.find(0, name_start)
        if name_end < 0:
            raise ValueError("설치기 메타데이터 스트림 이름이 올바르지 않습니다.")
        name = bytes(data[name_start:name_end])
        if name == b"#GUID":
            guid_offset = metadata + offset
            if size < 16 or guid_offset + 16 > len(data):
                raise ValueError("설치기 MVID 위치가 올바르지 않습니다.")
            break
        cursor = (name_end + 1 + 3) & ~3
    if guid_offset is None:
        raise ValueError("설치기 MVID를 찾지 못했습니다.")

    struct.pack_into("<I", data, pe + 8, 0)
    data[guid_offset:guid_offset + 16] = b"\0" * 16
    mvid = bytearray(hashlib.sha256(data).digest()[:16])
    mvid[6] = (mvid[6] & 0x0F) | 0x40
    mvid[8] = (mvid[8] & 0x3F) | 0x80
    data[guid_offset:guid_offset + 16] = mvid
    path.write_bytes(data)


def _verify_official_zip(zip_path: Path, version: str) -> None:
    if zip_path.is_symlink() or not zip_path.is_file():
        raise ValueError(f"공식 배포 ZIP 파일을 찾을 수 없습니다: {zip_path}")
    expected_name = _official_zip_name(version)
    if zip_path.name != expected_name:
        raise ValueError(f"표준 배포 파일 이름만 사용할 수 있습니다: {expected_name}")

    document = {
        "version": version,
        "size": zip_path.stat().st_size,
        "sha256": _sha256_file(zip_path),
    }
    # Checks the archive size/hash, manifest version and every manifest entry
    # hash, while rejecting traversal, links, duplicates and unsafe names.
    updater_core._verify_archive(zip_path, document)

    with zipfile.ZipFile(zip_path) as archive:
        actual = set(archive.namelist())
    expected = _expected_archive_names()
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        raise ValueError(
            "공식 배포 ZIP의 파일 집합이 올바르지 않습니다. "
            f"누락={missing[:5]!r} 추가={extra[:5]!r}"
        )


def _copy_official_zip_to_private(zip_path: Path, temporary: Path, version: str) -> Path:
    """Copy the input once; verify and embed only this private snapshot."""
    expected_name = _official_zip_name(version)
    if zip_path.is_symlink() or not zip_path.is_file():
        raise ValueError(f"공식 배포 ZIP 파일을 찾을 수 없습니다: {zip_path}")
    if zip_path.name != expected_name:
        raise ValueError(f"표준 배포 파일 이름만 사용할 수 있습니다: {expected_name}")
    copied = temporary / expected_name
    with zip_path.open("rb") as source, copied.open("xb") as destination:
        shutil.copyfileobj(source, destination, length=1024 * 1024)
    return copied


def _publish_artifacts(compiled_exe: Path, output_exe: Path, checksum_file: Path) -> str:
    """Exclusively create final artifacts and remove only this invocation's files."""
    created_output = False
    created_checksum = False
    try:
        with compiled_exe.open("rb") as source, output_exe.open("xb") as destination:
            created_output = True
            shutil.copyfileobj(source, destination, length=1024 * 1024)
        digest = _sha256_file(output_exe)
        with checksum_file.open("x", encoding="utf-8", newline="\n") as check:
            created_checksum = True
            check.write(f"{digest}  {output_exe.name}\n")
        return digest
    except BaseException:
        if created_checksum:
            checksum_file.unlink(missing_ok=True)
        if created_output:
            output_exe.unlink(missing_ok=True)
        raise


def build_setup(zip_path: Path, output_exe: Path, version: str = DEFAULT_VERSION) -> dict:
    version = _validate_version(version)
    zip_path = Path(zip_path)
    output_exe = Path(os.path.abspath(os.fspath(output_exe)))
    checksum_file = Path(str(output_exe) + ".sha256")

    if output_exe.suffix.lower() != ".exe":
        raise ValueError(f"출력 경로는 .exe 파일이어야 합니다: {output_exe}")
    if output_exe.is_relative_to(ROOT):
        raise ValueError(f"출력 파일은 저장소({ROOT}) 바깥에 있어야 합니다: {output_exe}")
    if os.path.lexists(output_exe) or os.path.lexists(checksum_file):
        raise FileExistsError(
            f"같은 이름의 설치기 또는 체크섬이 이미 있습니다: {output_exe}"
        )

    if not CSC_PATH.is_file():
        raise FileNotFoundError(f"C# 컴파일러를 찾을 수 없습니다: {CSC_PATH}")

    icon_path = ROOT / "assets" / "icon.ico"
    cs_code = CS_TEMPLATE.replace("__VERSION__", version)

    if not output_exe.parent.is_dir():
        output_exe.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="syeon-setup-build-") as tmpdir:
        temporary = Path(tmpdir)
        # The original path is never read again after this copy.  The same
        # private snapshot is verified and embedded, closing the check/use gap.
        private_zip = _copy_official_zip_to_private(zip_path, temporary, version)
        _verify_official_zip(private_zip, version)
        cs_file = temporary / "SetupProgram.cs"
        cs_file.write_text(cs_code, encoding="utf-8")
        compiled_exe = temporary / "SyeonPet-Setup.exe"

        cmd = [
            str(CSC_PATH),
            "-nologo",
            "-optimize+",
            "-utf8output",
            "/target:winexe",
            f"/resource:{private_zip},SyeonPetPayload.zip",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Drawing.dll",
            "/reference:System.IO.Compression.dll",
            "/reference:System.IO.Compression.FileSystem.dll",
            "/reference:System.Web.Extensions.dll",
            f"/out:{compiled_exe}",
        ]
        if icon_path.is_file():
            cmd.append(f"/win32icon:{icon_path}")
        cmd.append(str(cs_file))

        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            raise RuntimeError(f"Setup exe 컴파일 실패: rc={res.returncode}\nstdout={res.stdout}\nstderr={res.stderr}")
        if not compiled_exe.is_file():
            raise RuntimeError("Setup exe 컴파일 결과물이 없습니다.")
        _canonicalize_setup_exe(compiled_exe)
        sha256 = _publish_artifacts(compiled_exe, output_exe, checksum_file)

    return {
        "output": str(output_exe),
        "sha256": sha256,
        "size": output_exe.stat().st_size,
        "version": version,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", required=True, type=Path, help="Path to SyeonPet-X.Y.Z-windows.zip")
    parser.add_argument("--output", required=True, type=Path, help="Path to output Setup exe")
    parser.add_argument("--version", default=DEFAULT_VERSION, help="Stable release version X.Y.Z")
    args = parser.parse_args()

    try:
        result = build_setup(args.zip, args.output, args.version)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"빌드 실패: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
