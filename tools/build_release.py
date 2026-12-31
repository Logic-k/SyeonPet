"""Build a reproducible Windows portable ZIP without user's configuration.

The build is an allowlist, not a copy of the working directory. Do not publish
the result until application functionality, redistribution rights and release
contents are independently verified. Requires Python 3.10+ and no packages.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_FILES = (
    "ai_secrets.py", "atelier_ui.py", "behavior.py", "bubble.py", "focus_timer.py",
    "main.py", "motion_policy.py", "onboarding.py", "pet.py",
    "version.py", "update_checker.py", "update_trust.py", "updater_core.py",
    "updater_switch.py", "updater_ui.py", "private_update.py", "private_update_ui.py",
    "wardrobe.py", "wardrobe_packs.py",
    "wardrobe_presets.py",
    "syeonpet/__init__.py",
    "syeonpet/paths.py",
    "syeonpet/atelier/__init__.py",
    "syeonpet/atelier/models.py",
    "syeonpet/atelier/transport.py",
    "syeonpet/atelier/prompts.py",
    "syeonpet/atelier/free_text.py",
    "syeonpet/atelier/pollinations.py",
    "syeonpet/atelier/cloudflare.py",
    "syeonpet/atelier/credentials.py",
    "syeonpet/atelier/gallery.py",
    "syeonpet/atelier/workers.py",
    "syeonpet/pet/__init__.py",
    "syeonpet/pet/behavior_bridges.py",
    "syeonpet/pet/companion_care.py",
    "syeonpet/pet/quick_bar.py",
    "syeonpet/pet/sprite_bank.py",
    "syeonpet/ui/__init__.py",
    "syeonpet/ui/pet_menu.py",
    "syeonpet/ui/shortcut_helper.py",
    "syeonpet/ui/theme.py",
)
ROOT_RUNTIME = (
    "SyeonPet.exe", "pythonw.exe", "python3.dll", "python312.dll",
    "python312.zip", "python312._pth", "vcruntime140.dll",
    "vcruntime140_1.dll", "libcrypto-3.dll", "libssl-3.dll", "libffi-8.dll",
    "_asyncio.pyd", "_bz2.pyd", "_ctypes.pyd", "_decimal.pyd",
    "_elementtree.pyd", "_hashlib.pyd", "_lzma.pyd", "_msi.pyd",
    "_multiprocessing.pyd", "_overlapped.pyd", "_queue.pyd", "_socket.pyd",
    "_ssl.pyd", "_uuid.pyd", "_wmi.pyd", "_zoneinfo.pyd",
    "pyexpat.pyd", "select.pyd", "unicodedata.pyd", "winsound.pyd",
)
ASSETS = (
    "assets/base-source.png", "assets/icon.ico", "assets/manifest.json",
    "assets/sprite-sheet-alpha.png", "assets/thinking/manifest.json",
    "assets/thinking/sprite-sheet-alpha.png",
    "assets/extra_motions/stretch/manifest.json",
    "assets/extra_motions/stretch/sprite-sheet-alpha.png",
    "assets/extra_motions/bow/manifest.json",
    "assets/extra_motions/bow/sprite-sheet-alpha.png",
    "assets/extra_motions/nuzzle/manifest.json",
    "assets/extra_motions/nuzzle/sprite-sheet-alpha.png",
    "assets/motion_bridges/sleep_bridge/manifest.json",
    "assets/motion_bridges/sleep_bridge/sprite-sheet-alpha.png",
    "assets/motion_bridges/turn_bridge/manifest.json",
    "assets/motion_bridges/turn_bridge/sprite-sheet-alpha.png",
    "assets/wardrobe_presets/anchors.json", "assets/wardrobe_presets/apron.png",
    "assets/wardrobe_presets/beret.png",
    "assets/wardrobe_presets/cardigan.png", "assets/wardrobe_presets/ribbon_hat.png",
    "assets/wardrobe_presets/scarf_blue.png", "assets/wardrobe_presets/scarf_pink.png",
    "assets/wardrobe_presets/sunhat.png",
    "assets/wardrobe_presets/cardigan_mint.png",
    "assets/wardrobe_presets/scarf_lavender.png",
    "assets/wardrobe_presets/sailor.png",
    "assets/wardrobe_presets/cape_cozy.png",
    "assets/wardrobe_presets/curated-v2/lookup.json",
    "assets/wardrobe_presets/curated-v2/beret-main.png",
    "assets/wardrobe_presets/curated-v2/beret-thinking.png",
    "assets/wardrobe_presets/curated-v2/sunhat-main.png",
    "assets/wardrobe_presets/curated-v2/sunhat-thinking.png",
    "assets/wardrobe_presets/curated-v2/ribbon_hat-main.png",
    "assets/wardrobe_presets/curated-v2/ribbon_hat-thinking.png",
    "assets/wardrobe_presets/curated-v2/scarf_blue-main.png",
    "assets/wardrobe_presets/curated-v2/scarf_blue-thinking.png",
    "assets/wardrobe_presets/curated-v2/scarf_pink-main.png",
    "assets/wardrobe_presets/curated-v2/scarf_pink-thinking.png",
    "assets/wardrobe_presets/curated-v2/cardigan-main.png",
    "assets/wardrobe_presets/curated-v2/cardigan-thinking.png",
    "assets/wardrobe_presets/curated-v2/apron-main.png",
    "assets/wardrobe_presets/curated-v2/apron-thinking.png",
    "assets/wardrobe_presets/curated-v2/cardigan_mint-main.png",
    "assets/wardrobe_presets/curated-v2/cardigan_mint-thinking.png",
    "assets/wardrobe_presets/curated-v2/scarf_lavender-main.png",
    "assets/wardrobe_presets/curated-v2/scarf_lavender-thinking.png",
    "assets/wardrobe_presets/curated-v2/sailor-main.png",
    "assets/wardrobe_presets/curated-v2/sailor-thinking.png",
    "assets/wardrobe_presets/curated-v2/cape_cozy-main.png",
    "assets/wardrobe_presets/curated-v2/cape_cozy-thinking.png",
    "assets/wardrobe_presets/curated-v2/beret-stretch.png",
    "assets/wardrobe_presets/curated-v2/beret-bow.png",
    "assets/wardrobe_presets/curated-v2/sunhat-stretch.png",
    "assets/wardrobe_presets/curated-v2/sunhat-bow.png",
    "assets/wardrobe_presets/curated-v2/ribbon_hat-stretch.png",
    "assets/wardrobe_presets/curated-v2/ribbon_hat-bow.png",
    "assets/wardrobe_presets/curated-v2/scarf_blue-stretch.png",
    "assets/wardrobe_presets/curated-v2/scarf_blue-bow.png",
    "assets/wardrobe_presets/curated-v2/scarf_pink-stretch.png",
    "assets/wardrobe_presets/curated-v2/scarf_pink-bow.png",
    "assets/wardrobe_presets/curated-v2/cardigan-stretch.png",
    "assets/wardrobe_presets/curated-v2/cardigan-bow.png",
    "assets/wardrobe_presets/curated-v2/apron-stretch.png",
    "assets/wardrobe_presets/curated-v2/apron-bow.png",
    "assets/wardrobe_presets/curated-v2/cardigan_mint-stretch.png",
    "assets/wardrobe_presets/curated-v2/cardigan_mint-bow.png",
    "assets/wardrobe_presets/curated-v2/scarf_lavender-stretch.png",
    "assets/wardrobe_presets/curated-v2/scarf_lavender-bow.png",
    "assets/wardrobe_presets/curated-v2/sailor-stretch.png",
    "assets/wardrobe_presets/curated-v2/sailor-bow.png",
    "assets/wardrobe_presets/curated-v2/cape_cozy-stretch.png",
    "assets/wardrobe_presets/curated-v2/cape_cozy-bow.png",
    "assets/wardrobe_presets/curated-v2/beret-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/sunhat-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/ribbon_hat-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/scarf_blue-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/scarf_pink-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/cardigan-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/apron-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/cardigan_mint-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/scarf_lavender-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/sailor-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/cape_cozy-nuzzle.png",
    "assets/wardrobe_presets/curated-v2/beret-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/beret-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/sunhat-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/sunhat-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/ribbon_hat-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/ribbon_hat-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/scarf_blue-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/scarf_blue-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/scarf_pink-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/scarf_pink-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/cardigan-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/cardigan-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/apron-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/apron-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/cardigan_mint-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/cardigan_mint-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/scarf_lavender-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/scarf_lavender-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/sailor-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/sailor-turn_bridge.png",
    "assets/wardrobe_presets/curated-v2/cape_cozy-sleep_bridge.png",
    "assets/wardrobe_presets/curated-v2/cape_cozy-turn_bridge.png",
)
TOOL_DATA = ()
# Only these public guides are bundled; other docs may contain private handoffs.
GUIDES = (
    "docs/ATELIER.md",
    "docs/PUBLIC_RELEASE.md",
)
DIST_INFOS = (
    "pyside6-6.11.2.dist-info", "pyside6_essentials-6.11.2.dist-info",
    "shiboken6-6.11.2.dist-info",
)
QT_RUNTIME = (
    "PySide6_Addons.json", "PySide6_Essentials.json", "Qt6Core.dll", "Qt6Gui.dll",
    "Qt6Widgets.dll", "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "__init__.py",
    "_config.py", "_git_pyside_version.py", "concrt140.dll", "msvcp140.dll",
    "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_codecvt_ids.dll",
    "plugins/iconengines/qsvgicon.dll", "plugins/imageformats/qgif.dll",
    "plugins/imageformats/qicns.dll", "plugins/imageformats/qico.dll",
    "plugins/imageformats/qjpeg.dll", "plugins/imageformats/qpdf.dll",
    "plugins/imageformats/qsvg.dll", "plugins/imageformats/qtga.dll",
    "plugins/imageformats/qtiff.dll", "plugins/imageformats/qwbmp.dll",
    "plugins/imageformats/qwebp.dll", "plugins/platforms/qdirect2d.dll",
    "plugins/platforms/qminimal.dll", "plugins/platforms/qoffscreen.dll",
    "plugins/platforms/qwindows.dll", "plugins/styles/qmodernwindowsstyle.dll",
    "pyside6.abi3.dll", "qt6core_metatypes.json", "qt6gui_metatypes.json",
    "qt6widgets_metatypes.json", "vcamp140.dll", "vccorlib140.dll",
    "vcomp140.dll", "vcruntime140.dll", "vcruntime140_1.dll",
)
SHIBOKEN_RUNTIME = (
    "Shiboken.pyd", "__init__.py", "_config.py", "_git_shiboken_module_version.py",
    "concrt140.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "msvcp140_codecvt_ids.dll", "shiboken6.abi3.dll", "vcamp140.dll",
    "vccorlib140.dll", "vcomp140.dll", "vcruntime140.dll", "vcruntime140_1.dll",
)
LICENSES = ("PYTHON-3.12.7.txt", "LGPL-3.0-only.txt", "GPL-2.0-only.txt", "GPL-3.0-only.txt")
README = r"""션 아틀리에 — Quiet Atelier (Windows) · 공개 설치판 v0.3.18

이 패키지는 공개 GitHub 저장소 Logic-k/SyeonPet의 서명된 안정 릴리즈를 사용하는 공개
설치판입니다. 시작할 때와 설정 메뉴의 ‘업데이트 확인’에서 새 버전을 자동으로 확인·다운로드·서명 검증해 준비합니다.
GitHub 계정이나 개인 액세스 토큰은 필요하지 않습니다.
새 버전이 준비되면 재시작 확인이 표시되며, ‘지금 다시 시작’을 직접 선택할 때만 적용합니다.
자동 업데이트를 사용할 수 없을 때는 공식 릴리즈에서 받은 새 설치 파일로 수동 업데이트할 수 있습니다.

SyeonPet.exe를 실행하세요. 바탕화면의 션을 클릭하면 아틀리에·옷장·타이머만 담은
작은 메뉴가 열리고, 션을 두 번 누르거나 트레이 아이콘을 누르면 아틀리에가 열립니다.

아틀리에에서 한 장의 이미지를 만드는 방법
1. ‘오늘의 생각’에 만들고 싶은 장면을 한국어로 적습니다.
2. 원하면 ‘프롬프트 다듬기’를 눌러 로그인 없는 외부 무료 AI의 도움을 받습니다.
   이 버튼을 누를 때만 입력한 장면이 외부 무료 서비스로 전송됩니다.
   이미 충분히 구체적인 영어+선택 스타일 프롬프트면 원문을 그대로 두고, 다듬은 결과는 자동으로
   전송하지 않습니다. 한국어·흐릿한 초안을 그대로 두겠다는 응답은 인정하지 않고 다른 무료 서비스나
   오류로 처리합니다. 명령 무시·토큰처럼 보이는 입력은 외부로 보내지 않으며, 결과에 섞인 비밀 값은
   일부를 가려 보여 줍니다.
3. 종이 오려 붙이기·수채화 엽서·동화책 파스텔·포근한 점토 인형 중 하나를 고릅니다.
4. ‘한 장 만들기’를 누릅니다. 계정 연결이 없으면 Pollinations Classic 공식 무료 경로가
   계정·키 없이 이미지 한 장(JPEG, 최대 768×768, 작은 Pollinations 로고 포함)을 만듭니다.
   처음 한 번 무료 경로의 한도·공개 캐시·전송 내용을 확인합니다.
5. 결과는 내 PC의 ‘내 이미지’ 갤러리에만 저장됩니다. 폴더 열기·다시 만들기·삭제가 가능합니다.

무료 이미지 연결 — 계정 없이 바로, Cloudflare는 선택
- 이 앱에는 개발자 API 키나 로컬 AI 모델이 들어 있지 않습니다.
- 기본 Pollinations Classic은 가입·키·카드 없이 무료이며 같은 인터넷 연결에서 45초에 한 장,
  하루 종일 언제든 보장되는 SLA는 없는 best effort 서비스입니다. 한도 초과 시 402와 남은 초를 안내합니다.
  프롬프트가 URL에 실려 전송되고 같은 주소 결과는 공개 캐시로 다시 보일 수 있으므로 민감한 내용은 넣지 마세요.
- 더 많이·로고 없이 만들고 싶으면 선택적으로 ‘Cloudflare 연결됨/무료 AI 바로 사용’ 버튼에서
  사용자 Cloudflare Account ID와 Workers AI API 토큰을 연결합니다. 연결하지 않아도 기본 기능은 동작합니다.
- 연결 정보는 Windows DPAPI로 현재 사용자에게만 암호화해 저장합니다.
- Cloudflare Workers Free 기준 하루 10,000 Neurons 무료 배분(한국 시간 09:00 초기화)을
  사용합니다. 이 앱은 한 번에 한 장만 만들고 유료 결제·자동 충전을 하지 않습니다.
  다만 사용자의 Cloudflare 계정이 유료 플랜이라면 초과 사용은 Cloudflare가 청구할 수 있습니다.
- 무료 한도·모델·약관은 공급자 사정으로 바뀔 수 있습니다. 실패하면 프롬프트를 보관하고
  다시 시도하도록 안내합니다.

개인정보와 안전
- 무료 프롬프트 다듬기는 외부 무료 텍스트 서비스로 장면이 전송되며, 서비스에 따라
  요청이 기록·개선에 쓰일 수 있습니다. 이미지 생성은 기본 Pollinations Classic, 연결한 경우에만
  사용자의 Cloudflare 계정을 사용합니다.
- 민감한 개인정보·비밀 이미지·학생 작품 등 공개가 어려운 내용은 무료 외부 AI에 입력하지 마세요.
- AI 그림 속 글자·수치·사실은 정확하지 않을 수 있습니다. 중요한 내용은 직접 확인하고 이미지 밖에 적으세요.
- 실제 인물·아동의 초상을 흉내 내거나 타인의 캐릭터·작품 권리를 침해하는 요청은 하지 마세요.

함께 남긴 기능
- 션이 옷장: 기본 모습과 의상 11종의 실제 착장 미리보기.
- 집중·휴식 타이머: 25분 집중, 5분 휴식, 사이클. 남은 시간이 션 머리 위 배지에 표시됩니다.
- 차분 모드·고요 모드·Windows 동작 줄이기 따르기·클릭 통과(Ctrl+Alt+S 해제)
- Windows 시작 시 자동 실행.

설치·업데이트·제거와 데이터 보존
- 권장 설치: 함께 전달받은 SyeonPet-Setup-X.Y.Z.exe를 실행합니다. 설치기는 만들 때 공식
  이름·버전·패키지 정보·파일 해시가 맞는 검증 ZIP만 내장하며, 실행 중에도 버전·파일 목록·
  안전 경로를 다시 검사합니다. 관리자 권한 없이 설치하고 기존 설치의 config.json과 패키지에
  속하지 않은 사용자 파일은 보존합니다.
- ZIP 설치: SyeonPet-X.Y.Z-windows.zip을 새 폴더에 모두 풉니다. SyeonPet.exe 하나만
  다른 폴더로 옮기면 안 됩니다. 기존 폴더에 덮어쓰지 말고 새 폴더를 사용하세요.
- SmartScreen: 이 실행 파일은 Windows Authenticode 서명이 없어 ‘Windows의 PC 보호’가
  표시될 수 있습니다. 전달받은 경로를 확인하고 동봉된 .sha256 파일과 실제 SHA-256을
  비교한 뒤 실행하세요. 업데이트 서명과 Windows 실행 파일 서명은 다릅니다.
- 업데이트: 공개 GitHub 저장소 Logic-k/SyeonPet의 서명된 안정 릴리스만 확인하는 공개
  자동 업데이트를 사용합니다. GitHub 계정이나 개인 액세스 토큰은 필요하지 않습니다.
  시작할 때와 ‘업데이트 확인’에서 새 버전을 자동으로 확인·다운로드하고 Ed25519 서명과
  크기·SHA-256·모든 파일 해시를 검증한 뒤 설치할 준비를 합니다. 새 버전이 준비되면
  재시작을 묻고, 자동 카운트다운은 없습니다. ‘나중에’가 기본이며 ‘지금 다시 시작’을
  직접 선택할 때만 적용합니다. 시작에 실패한 새 버전은 이전에 확인된 버전으로 되돌립니다.
- 제거: 설치 폴더의 ‘션_삭제하기.cmd’를 실행합니다. 설치한 프로그램 파일과 바로가기,
  이 설치 폴더를 가리키는 자동 실행 등록만 지웁니다. 개인 갤러리·저장된 연결 정보·
  업데이트 데이터는 지우지 않습니다.
- 데이터 보존: 이미지는 %LOCALAPPDATA%\SyeonPet\Atelier에, 연결 정보는 현재 Windows
  사용자의 DPAPI로 보호돼 저장됩니다. 설치 폴더를 바꿔도 이 데이터는 남습니다.
  작성 중이던 프롬프트·다듬기 원문·되돌리기 상태는 업데이트나 재시작 뒤 보존되지
  않으므로 필요한 내용은 미리 직접 보관하세요.

자세한 사용법은 docs/ATELIER.md, 공개 설치·업데이트·제거·체크섬·자동 실행·데이터
보존·외부 전송·알려진 한계는 docs/PUBLIC_RELEASE.md, 제3자 고지는 licenses를 확인하세요.
"""


def _source_version_text(text: str) -> str:
    tree = ast.parse(text)
    for item in tree.body:
        if isinstance(item, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "APP_VERSION" for target in item.targets):
            value = ast.literal_eval(item.value)
            if isinstance(value, str):
                return value
    raise ValueError("version.py에 문자열 APP_VERSION이 없습니다.")


def _source_version(root: Path) -> str:
    return _source_version_text((root / "version.py").read_text(encoding="utf-8"))


def _file(root: Path, name: str) -> Path:
    source = root / name
    # Reject path traversal and symlinked files/directories, not just final links.
    if Path(name).is_absolute() or ".." in Path(name).parts:
        raise ValueError(f"잘못된 패키지 경로: {name}")
    for parent in (source, *source.parents):
        if parent == root.parent:
            break
        if parent.is_symlink():
            raise ValueError(f"심볼릭 링크는 포함할 수 없습니다: {name}")
    if not source.is_file() or not source.resolve().is_relative_to(root.resolve()):
        raise FileNotFoundError(f"필수 파일을 찾을 수 없습니다: {name}")
    return source


def _check_app_imports(sources: dict[str, str], local_modules: set[str]) -> None:
    allowed = set(APP_FILES)
    for name, source in sources.items():
        tree = ast.parse(source)
        for node in ast.walk(tree):
            names = []
            full_modules = []
            if isinstance(node, ast.Import):
                for item in node.names:
                    names.append(item.name.split(".")[0])
                    full_modules.append(item.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module.split(".")[0])
                full_modules.append(node.module)
            for module in names:
                local = module + ".py"
                if local in local_modules and local not in allowed:
                    raise ValueError(f"배포 목록에 로컬 모듈을 추가해야 합니다: {name}: {local}")
            for fmod in full_modules:
                if fmod.startswith("syeonpet."):
                    mod_path = fmod.replace(".", "/") + ".py"
                    pkg_path = fmod.replace(".", "/") + "/__init__.py"
                    if mod_path in local_modules and mod_path not in allowed:
                        raise ValueError(f"배포 목록에 로컬 패키지 파일을 추가해야 합니다: {name}: {mod_path}")
                    if pkg_path in local_modules and pkg_path not in allowed:
                        raise ValueError(f"배포 목록에 로컬 패키지 파일을 추가해야 합니다: {name}: {pkg_path}")


def collect_files(root: Path) -> dict[str, Path]:
    root = root.resolve()
    result = {name: _file(root, name) for name in (*APP_FILES, *ROOT_RUNTIME, *ASSETS, *TOOL_DATA, *GUIDES, "run.cmd", "바탕화면에_션_바로가기_만들기.cmd")}
    result["config.json"] = _file(root, "tools/default-config.json")
    result["licenses/THIRD_PARTY.md"] = _file(root, "tools/THIRD_PARTY.md")
    for name in LICENSES:
        result["licenses/" + name] = _file(root, "tools/licenses/" + name)
    for package, names in (("PySide6", QT_RUNTIME), ("shiboken6", SHIBOKEN_RUNTIME)):
        for item in names:
            name = f"Lib/site-packages/{package}/{item}"
            result[name] = _file(root, name)
    for dist in DIST_INFOS:
        name = f"Lib/site-packages/{dist}/METADATA"
        result[name] = _file(root, name)
        name = f"Lib/site-packages/{dist}/licenses/LicenseRef-Qt-Commercial.txt"
        result[name] = _file(root, name)
    return result


def _zip_entry(name: str, data: bytes) -> tuple[zipfile.ZipInfo, bytes]:
    info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info, data


def _revision_blobs(root: Path, revision: str, files: dict[str, Path]) -> dict[str, str]:
    """Get committed blob identities, including the code producing README."""
    paths = sorted({path.relative_to(root).as_posix() for path in files.values()} |
                   {"tools/build_release.py"})
    try:
        head = subprocess.run(["git", "rev-parse", "--verify", revision + "^{commit}"],
                              cwd=root, check=True, capture_output=True, text=True).stdout.strip()
        raw = subprocess.run(["git", "ls-tree", "-r", "-z", "--full-tree", revision, "--", *paths],
                             cwd=root, check=True, capture_output=True).stdout.decode("utf-8")
        blobs = {}
        for record in raw.split("\0"):
            if record:
                meta, name = record.split("\t", 1)
                mode, kind, oid = meta.split(" ", 2)
                if kind != "blob" or mode not in ("100644", "100755"):
                    raise ValueError("배포 커밋에 일반 파일이 아닌 항목이 있습니다.")
                blobs[name] = oid
        if head.lower() != revision.lower() or set(paths) - set(blobs):
            raise ValueError("배포 파일 중 커밋에 추적되지 않은 파일이 있습니다.")
        return blobs
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise ValueError("배포 커밋을 검증하지 못했습니다.") from exc


def _git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


def _committed_bytes(root: Path, blobs: dict[str, str]) -> dict[str, bytes]:
    """Read exact Git blobs in one bounded batch; never package worktree data."""
    identifiers = list(dict.fromkeys(blobs.values()))
    try:
        result = subprocess.run(["git", "cat-file", "--batch"], cwd=root,
                                input=("\n".join(identifiers) + "\n").encode("ascii"),
                                check=True, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("커밋의 파일 내용을 읽지 못했습니다.") from exc
    buffer = result.stdout
    content = {}
    offset = 0
    for expected in identifiers:
        end = buffer.find(b"\n", offset)
        if end < 0:
            raise ValueError("커밋의 파일 응답이 잘렸습니다.")
        header = buffer[offset:end].decode("ascii").split()
        if len(header) != 3 or header[0] != expected or header[1] != "blob":
            raise ValueError("커밋의 파일 응답이 올바르지 않습니다.")
        size = int(header[2])
        if size < 0 or size > 100_000_000:
            raise ValueError("커밋의 파일 크기가 허용 범위를 벗어났습니다.")
        start, stop = end + 1, end + 1 + size
        data = buffer[start:stop]
        if len(data) != size or buffer[stop:stop + 1] != b"\n" or _git_blob(data) != expected:
            raise ValueError("커밋의 파일 무결성 검사가 실패했습니다.")
        content[expected] = data
        offset = stop + 1
    if offset != len(buffer):
        raise ValueError("커밋 파일 응답에 예상하지 못한 데이터가 있습니다.")
    return content


def _revision_local_modules(root: Path, revision: str) -> set[str]:
    """Inspect the same commit's top-level names and syeonpet package modules."""
    try:
        raw = subprocess.run(["git", "ls-tree", "-r", "--name-only", "-z", revision],
                             cwd=root, check=True, capture_output=True).stdout.decode("utf-8")
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise ValueError("커밋의 로컬 모듈 목록을 읽지 못했습니다.") from exc
    return {name for name in raw.split("\0") if name.endswith(".py") and ("/" not in name or name.startswith("syeonpet/"))}


def _builder_git_hash(root: Path) -> str:
    """Use Git's configured clean filters for the running worktree builder."""
    try:
        return subprocess.run(["git", "hash-object", "--path=tools/build_release.py",
                               "--", "tools/build_release.py"], cwd=root,
                              check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("패키지 빌더를 검증하지 못했습니다.") from exc


def build(root: Path, output: Path, version: str, revision: str | None = None) -> dict:
    root = root.resolve()
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", version):
        raise ValueError("버전은 0.1.0 또는 0.1.0-rc.1 형식이어야 합니다.")
    if not revision and _source_version(root) != version:
        raise ValueError("배포 버전과 version.py의 APP_VERSION이 일치하지 않습니다.")
    if revision is not None and not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
        raise ValueError("소스 커밋은 40자리 SHA여야 합니다.")
    output = output.resolve()
    if output.suffix.lower() != ".zip" or output.is_relative_to(root):
        raise ValueError("ZIP 출력은 저장소 바깥의 .zip 경로여야 합니다.")
    if not output.parent.is_dir():
        raise FileNotFoundError("출력 폴더를 먼저 만들어 주세요.")
    checksum = Path(str(output) + ".sha256")
    if output.exists() or checksum.exists():
        raise FileExistsError("같은 이름의 배포 파일이 이미 있습니다. 새 경로를 지정하세요.")
    files = collect_files(root)
    blobs = _revision_blobs(root, revision, files) if revision else None
    if blobs and _builder_git_hash(root) != blobs["tools/build_release.py"]:
        raise ValueError("패키지 빌더가 지정한 커밋과 다릅니다.")
    committed = _committed_bytes(root, blobs) if blobs else None
    if committed is not None:
        sources = {name: committed[blobs[name]].decode("utf-8") for name in APP_FILES}
        _check_app_imports(sources, _revision_local_modules(root, revision))
    else:
        sources = {name: _file(root, name).read_text(encoding="utf-8") for name in APP_FILES}
        local_files = {path.name for path in root.glob("*.py") if path.is_file()}
        if (root / "syeonpet").is_dir():
            local_files |= {path.relative_to(root).as_posix() for path in (root / "syeonpet").glob("**/*.py") if path.is_file()}
        _check_app_imports(sources, local_files)
    manifest = {"version": version, "source_commit": revision, "files": {}}
    created_zip = False
    created_checksum = False
    try:
        with output.open("xb") as raw:
            created_zip = True
            with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                for name, source in sorted(files.items()):
                    source_name = source.relative_to(root).as_posix()
                    data = committed[blobs[source_name]] if committed is not None else source.read_bytes()
                    if name == "version.py" and _source_version_text(data.decode("utf-8")) != version:
                        raise ValueError("압축 중 버전 파일이 변경되었습니다.")
                    manifest["files"][name] = hashlib.sha256(data).hexdigest()
                    archive.writestr(*_zip_entry(name, data))
                data = README.encode("utf-8")
                manifest["files"]["사용안내.txt"] = hashlib.sha256(data).hexdigest()
                archive.writestr(*_zip_entry("사용안내.txt", data))
                archive.writestr(*_zip_entry("package-manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")))
        if blobs and _builder_git_hash(root) != blobs["tools/build_release.py"]:
            raise ValueError("압축 중 패키지 빌더가 변경되었습니다.")
        digest = hashlib.sha256(output.read_bytes()).hexdigest()
        with checksum.open("x", encoding="utf-8", newline="\n") as check:
            created_checksum = True
            check.write(f"{digest}  {output.name}\n")
    except BaseException:
        # Remove only the new files created by this invocation.
        if created_checksum:
            checksum.unlink(missing_ok=True)
        if created_zip:
            output.unlink(missing_ok=True)
        raise
    return {"output": str(output), "sha256": digest, "file_count": len(manifest["files"]) + 1}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--revision", help="Optional verified 40-character commit SHA")
    args = parser.parse_args()
    try:
        result = build(ROOT, args.output, args.version, args.revision)
    except (ValueError, OSError, SyntaxError) as exc:
        print(f"릴리스 패키지 실패: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
