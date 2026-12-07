# Third-party notices

Caezen Home itself is MIT licensed (see LICENSE). It includes and uses the following third-party software.

## Included in this repository

These files are copied into `ui/vendor/`.

| Component | Version | Licence | Copyright |
|---|---|---|---|
| xterm.js (`xterm.js`, `xterm.css`) | 5.x (vendored; the files do not state the exact version) | MIT | Copyright (c) 2014 The xterm.js authors (https://github.com/xtermjs/xterm.js); portions Copyright (c) 2012-2013, Christopher Jeffrey; portions Copyright (c) 2011 Fabrice Bellard |
| xterm.js fit addon (`addon-fit.js`) | vendored; version not stated in the file | MIT | Copyright (c) 2017-2019, The xterm.js authors (https://github.com/xtermjs/xterm.js); Copyright (c) 2014-2016, SourceLair Private Company |

### MIT licence (xterm.js and its fit addon)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Installed, not included

These Python packages are listed in `requirements.txt` (pillow is in `requirements-dev.txt`; only the icon builder uses it) and installed by the user with `uv pip`. They are not
distributed with this repository.

| Package | Licence |
|---|---|
| mcp (the Model Context Protocol Python SDK; Local AI) | MIT |
| pywebview | BSD-3-Clause |
| pillow | MIT-CMU |
| pywin32 | PSF-2.0 |
| pywinpty | MIT |
| websockets | BSD-3-Clause |
| winotify | MIT |
| pytest, pytest-asyncio, pytest-xdist (tests only) | MIT |
