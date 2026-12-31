# Third-party runtime notices

This distribution contains Python 3.12.7, PySide6 Essentials 6.11.2,
Shiboken 6.11.2 and Qt 6.11.2 shared libraries from the existing source
tree. Their included license and package metadata files are under `licenses/`
and `Lib/site-packages/*dist-info/`. The runtime libraries are separate DLLs.

* Python license and source: https://www.python.org/downloads/release/python-3127/
* Qt for Python licenses: https://doc.qt.io/qtforpython-6.11/licenses.html
* PySide6 6.11.2 source: https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.2-src/pyside-setup-everywhere-src-6.11.2.zip
* Qt 6.11.2 source: https://download.qt.io/archive/qt/6.11/6.11.2/single/
* LGPL guidance: https://www.qt.io/development/open-source-lgpl-obligations

These notices identify upstream material; they do not establish that every
redistribution obligation or right to distribute the character artwork has
been independently verified. Review the exact components and rights before a
public release. The executable uses the replaceable external Python and Qt
files in its own directory; verify compatibility before replacing any DLL.

## Optional external AI services (not bundled code)

Quiet Atelier contains no local model weights, no on-device inference engine,
and no developer API key. Only when the user explicitly presses the related
button does it send that request over HTTPS to an external service:

* **Pollinations Classic** (`https://image.pollinations.ai/prompt/...`) is the
  account-free default image path. Official Classic documentation describes it
  as free, no signup, rate-limited (one image at least 45 seconds apart per IP),
  one anonymous model, JPEG with a small Pollinations logo, best effort. The
  prompt travels in the URL and identical URLs share a public cached result.
  No Pollinations code or model weights are included in this ZIP. Terms and
  privacy policy: https://pollinations.ai/terms and https://pollinations.ai/privacy
* **Cloudflare Workers AI** (`@cf/black-forest-labs/flux-1-schnell`) for image
  generation OPT-IN when the user connects their own Cloudflare account and
  Workers AI API token.
  Cloudflare's terms, Workers AI data-usage commitments and Black Forest Labs'
  model terms apply to that external service. No Cloudflare or BFL code or
  model weights are included in this ZIP.
* Keyless free text endpoints of Vireonix, JarvisClaw, Kilo Gateway and
  OVHcloud AI Endpoints for optional image-prompt refinement. Their availability,
  rate limits, model names and data-use policies are controlled by those
  operators and can change. No code or models from those operators are bundled.

The app never upgrades to a paid model or charges the user automatically.
Free-tier limits, account plan eligibility and provider terms must be checked
again before each release. These facts are engineering notes, not legal advice.
