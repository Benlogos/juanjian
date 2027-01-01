# 传递依赖逐项许可清单（v0.10.0，2026-12-29 核对；2026-12-30 Phase 2 增补 PySide6-Essentials / shiboken6）

数据来源：本机 `env/` 与 `pii-env/` 已安装发行包元数据（PEP 621 / PEP 639 / Trove Classifier）与随包许可文件；许可证原文逐包归档在 `licenses/transitive/<env>/<包名-版本>/`。

## 主环境 `env/`（121 个传递依赖 + 12 个直接依赖一份计；按发行包元数据整理，包名按 PEP 503 规范化排序）

| 包 | 版本 | 声明许可（元数据） | 归档的许可原文（相对包目录） |
|---|---|---|---|
| `aiofiles` | 25.1.0 | Apache-2.0 | `LICENSE`, `NOTICE` |
| `aiosqlite` | 0.22.1 | License :: OSI Approved :: MIT License | `LICENSE` |
| `annotated-doc` | 0.0.7 | MIT | `LICENSE` |
| `annotated-types` | 0.8.0 | MIT | `LICENSE` |
| `anyio` | 4.16.0 | MIT | `LICENSE` |
| `beautifulsoup4` | 4.15.0 | MIT License | `AUTHORS`, `LICENSE` |
| `brotli` | 1.2.1 | MIT | `LICENSE` |
| `certifi` | 2026.11.20 | MPL-2.0 | `LICENSE` |
| `cffi` | 2.1.1 | MIT-0 | `LICENSE` |
| `charset-normalizer` | 3.5.3 | MIT | `LICENSE` |
| `click` | 8.5.1 | BSD-3-Clause | `LICENSE.txt` |
| `cobble` | 0.1.4 | License :: OSI Approved :: BSD License | —（仅元数据声明） |
| `colorama` | 0.4.6 | License :: OSI Approved :: BSD License | `LICENSE.txt` |
| `cryptography` | 51.0.1 | Apache-2.0 OR BSD-3-Clause | `LICENSE`, `LICENSE.APACHE`, `LICENSE.BSD` |
| `distro` | 1.9.0 | Apache License, Version 2.0 | `LICENSE` |
| `docvortex` | 0.9.3 | MIT AND Apache-2.0 AND BSD-3-Clause | `LICENSE.md`, `NOTICE` |
| `et_xmlfile` | 2.0.0 | MIT | `LICENCE.python`, `LICENCE.rst` |
| `fastapi` | 0.168.0 | MIT | `LICENSE` |
| `fastapi_offline` | 1.7.7 | MIT | `LICENSE` |
| `filelock` | 4.5.1 | MIT | `LICENSE` |
| `flatbuffers` | 26.12.11 | Apache 2.0 | `LICENSE` |
| `fonttools` | 4.69.1 | MIT | `LICENSE`, `LICENSE.external` |
| `fsspec` | 2026.9.0 | BSD-3-Clause | `LICENSE` |
| `ftfy` | 6.3.1 | Apache-2.0 | `LICENSE.txt` |
| `gradio` | 6.33.0 | Apache-2.0 | `LICENSE`, `LICENSE-2`, `LICENSE-2`, `LICENSE-2`, `LICENSE-2`, `aiofiles.LICENSE`, `aiofiles.NOTICE`, `ffmpy.LICENSE` |
| `gradio_client` | 2.7.2 | Apache-2.0 | —（仅元数据声明） |
| `groovy` | 0.1.2 | License :: OSI Approved :: MIT License | `LICENSE` |
| `h11` | 0.16.0 | MIT | `LICENSE.txt` |
| `hf-gradio` | 0.4.1 | MIT | `LICENSE` |
| `hf-xet` | 1.8.2 | Apache-2.0 | `LICENSE` |
| `httpcore` | 1.0.9 | BSD-3-Clause | `LICENSE.md` |
| `httpcore2` | 2.18.1 | BSD-3-Clause | `LICENSE.md` |
| `httpx` | 0.29.0 | BSD-3-Clause | `LICENSE.md` |
| `httpx-retries` | 0.6.0 | License :: OSI Approved :: MIT License | `LICENSE` |
| `httpx2` | 2.18.1 | BSD-3-Clause | `LICENSE.md` |
| `huggingface_hub` | 2.7.0 | Apache-2.0 | `LICENSE` |
| `idna` | 3.22 | BSD-3-Clause | `LICENSE.md` |
| `jieba` | 0.42.1 | MIT | —（仅元数据声明） |
| `Jinja2` | 3.1.6 | License :: OSI Approved :: BSD License | `LICENSE.txt` |
| `jiter` | 0.19.0 | MIT | `LICENSE` |
| `json_repair` | 0.64.10 | MIT | `LICENSE` |
| `latex2mathml` | 3.81.1 | MIT | —（仅元数据声明） |
| `loguru` | 0.8.0 | License :: OSI Approved :: MIT License | `LICENSE` |
| `lxml` | 6.2.1 | BSD-3-Clause | `LICENSE.txt`, `LICENSES.txt` |
| `mammoth` | 1.13.1 | BSD-2-Clause | `LICENSE` |
| `markdown-it-py` | 4.3.0 | License :: OSI Approved :: MIT License | `LICENSE`, `LICENSE.markdown-it` |
| `MarkupSafe` | 3.0.4 | BSD-3-Clause | `LICENSE.txt` |
| `mathml2omml` | 0.0.2 | License :: OSI Approved :: MIT License | `LICENSE` |
| `mdurl` | 0.1.2 | License :: OSI Approved :: MIT License | `LICENSE` |
| `metafile-render` | 0.4.2 | MIT | `LICENSE` |
| `mineru` | 4.5.3 | LicenseRef-MinerU-Open-Source-License | `LICENSE`, `LICENSE.md`, `NOTICE` |
| `mineru-llama-cpp` | 0.2.4 | （元数据未声明，见归档许可文件） | `LICENSE` |
| `mineru-magika` | 1.0.3 | Apache-2.0 | `LICENSE` |
| `mineru_vl_utils` | 2.1.2 | Apache-2.0 | `LICENSE.md` |
| `ml_dtypes` | 0.7.0 | Apache-2.0 | `LICENSE`, `LICENSE.eigen` |
| `modelscope` | 1.40.3 | Apache-2.0 | `LICENSE` |
| `modelscope-hub` | 0.7.3 | Apache-2.0 | `LICENSE` |
| `mpmath` | 1.3.0 | BSD | `LICENSE` |
| `nh3` | 0.3.8 | MIT | `LICENSE` |
| `numpy` | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | `LICENSE`, `LICENSE-2.txt`, `LICENSE.md`, `LICENSE.txt`, `numpy/_core/include/numpy/libdivide/LICENSE.txt`, `numpy/_core/src/common/pythoncapi-compat/COPYING`, `numpy/_core/src/highway/LICENSE`, `numpy/_core/src/multiarray/dragon4_LICENSE.txt`, `numpy/_core/src/npysort/x86-simd-sort/LICENSE.md`, `numpy/_core/src/umath/svml/LICENSE`, `numpy/fft/pocketfft/LICENSE.md`, `numpy/linalg/lapack_lite/LICENSE.txt`, `numpy/ma/LICENSE`, `numpy/random/LICENSE.md`, `numpy/random/src/distributions/LICENSE.md`, `numpy/random/src/mt19937/LICENSE.md`, `numpy/random/src/pcg64/LICENSE.md`, `numpy/random/src/philox/LICENSE.md`, `numpy/random/src/sfc64/LICENSE.md`, `numpy/random/src/splitmix64/LICENSE.md` |
| `olefile` | 0.47 | BSD | `LICENSE-2.txt`, `LICENSE.txt`, `License.html`, `License.md` |
| `onnx` | 1.23.2 | Apache-2.0 | `LICENSE`, `NOTICE` |
| `onnxruntime-ep-webgpu` | 0.6.0 | MIT | `LICENSE`, `ThirdPartyNotices.txt` |
| `onnxruntime-windowsml` | 1.30.1.202610302006 | MIT License | `LICENSE` |
| `openai` | 2.54.0 | Apache-2.0 | `LICENSE` |
| `openpyxl` | 3.1.5 | MIT | `LICENCE.rst` |
| `opentelemetry-api` | 1.46.1 | Apache-2.0 | `LICENSE` |
| `orjson` | 3.13.0 | MPL-2.0 AND (Apache-2.0 OR MIT) | `LICENSE-APACHE`, `LICENSE-MIT`, `LICENSE-MPL-2.0` |
| `packaging` | 26.4 | Apache-2.0 OR BSD-2-Clause | `LICENSE`, `LICENSE.APACHE`, `LICENSE.BSD` |
| `pandas` | 3.1.2 | BSD-3-Clause | `LICENSE`, `LICENSES/BOTTLENECK_LICENCE`, `LICENSES/DATEUTIL_LICENSE`, `LICENSES/HAVEN_LICENSE`, `LICENSES/HAVEN_MIT`, `LICENSES/KLIB_LICENSE`, `LICENSES/MUSL_LICENSE`, `LICENSES/NUMPY_LICENSE`, `LICENSES/PACKAGING_LICENSE`, `LICENSES/PSF_LICENSE`, `LICENSES/PYPERCLIP_LICENSE`, `LICENSES/PYUPGRADE_LICENSE`, `LICENSES/SAS7BDAT_LICENSE`, `LICENSES/STATSBASE_JL_LICENSE`, `LICENSES/ULTRAJSON_LICENSE`, `LICENSES/XSIMD_LICENSE`, `subprojects/fast_float-8.2.10/LICENSE-APACHE`, `subprojects/fast_float-8.2.10/LICENSE-BOOST`, `subprojects/fast_float-8.2.10/LICENSE-MIT` |
| `pillow` | 13.0.0 | MIT-CMU | `LICENSE` |
| `protobuf` | 7.37.0 | BSD-3-Clause | `LICENSE` |
| `psutil` | 7.2.2 | BSD-3-Clause | `LICENSE` |
| `pyclipper` | 1.4.0 | MIT | `LICENSE` |
| `pycparser` | 3.12 | BSD-3-Clause | `LICENSE` |
| `pydantic` | 2.14.4 | MIT | `LICENSE` |
| `pydantic_core` | 2.50.5 | MIT | `LICENSE` |
| `pydub` | 0.25.1 | MIT | `LICENSE` |
| `Pygments` | 2.21.0 | BSD-2-Clause | `AUTHORS`, `LICENSE` |
| `pylatexenc` | 2.11 | MIT | `LICENSE.txt` |
| `pypdf` | 7.2.0 | BSD-3-Clause | `LICENSE` |
| `pypdfium2` | 5.15.2 | BSD-3-Clause, Apache-2.0, dependency licenses | `BUILD_LICENSES/SHARED/Apache-2.0.txt`, `BUILD_LICENSES/abseil.txt`, `BUILD_LICENSES/agg23.txt`, `BUILD_LICENSES/all_except_musl/llvm-libc.txt`, `BUILD_LICENSES/android/catapult.txt`, `BUILD_LICENSES/android/cpu_features.txt`, `BUILD_LICENSES/android/libunwind.txt`, `BUILD_LICENSES/cibw_musl/libgcc_and_libstdc++.txt`, `BUILD_LICENSES/dragonbox-Apache2-LLVM.txt`, `BUILD_LICENSES/dragonbox-Boost.txt`, `BUILD_LICENSES/fast_float.txt`, `BUILD_LICENSES/freetype.txt`, `BUILD_LICENSES/harfbuzz.txt`, `BUILD_LICENSES/highway.txt`, `BUILD_LICENSES/icu.txt`, `BUILD_LICENSES/lcms.txt`, `BUILD_LICENSES/libjpeg_turbo.ijg`, `BUILD_LICENSES/libjpeg_turbo.md`, `BUILD_LICENSES/libopenjpeg.txt`, `BUILD_LICENSES/libpng.txt`, `BUILD_LICENSES/libtiff.txt`, `BUILD_LICENSES/pbin_and_sbuild/brotli.txt`, `BUILD_LICENSES/pbin_and_sbuild/libyuv.txt`, `BUILD_LICENSES/pbin_musl/musl.txt`, `BUILD_LICENSES/pdfium-binaries.txt`, `BUILD_LICENSES/pdfium.txt`, `BUILD_LICENSES/simdutf.txt`, `BUILD_LICENSES/v8_xfa/bigint.txt`, `BUILD_LICENSES/v8_xfa/fdlibm.txt`, `BUILD_LICENSES/v8_xfa/fp16.txt`, `BUILD_LICENSES/v8_xfa/inspector_protocol.txt`, `BUILD_LICENSES/v8_xfa/strongtalk.txt`, `BUILD_LICENSES/v8_xfa/v8.txt`, `BUILD_LICENSES/zlib.txt`, `LICENSES/Apache-2.0.txt`, `LICENSES/BSD-3-Clause.txt`, `LICENSES/CC-BY-4.0.txt` |
| `pypptx-with-oxml` | 1.0.3 | MIT | `LICENSE` |
| `pyside6-essentials` | 6.12.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | `LGPL-3.0-only.txt`, `GPL-3.0-only.txt`, `LicenseRef-Qt-Commercial.txt` |
| `python-dateutil` | 4.0.0 | BSD-3-Clause | `AUTHORS.md`, `LICENSE` |
| `python-docx` | 1.2.0 | MIT | `LICENSE` |
| `python-multipart` | 0.0.34 | Apache-2.0 | `LICENSE.txt` |
| `pytz` | 2026.6 | MIT | `LICENSE.txt` |
| `PyYAML` | 6.0.4 | MIT | `LICENSE` |
| `reportlab` | 5.1.3 | BSD license (see license.txt for details), Copyright (c) 2000-2025, ReportLab Inc. | `LICENSE` |
| `requests` | 2.34.2 | Apache-2.0 | `LICENSE`, `NOTICE` |
| `resvg_py` | 0.5.0 | （元数据未声明，见归档许可文件） | `LICENSE` |
| `rich` | 15.0.0 | MIT | `LICENSE` |
| `rl_accel` | 0.9.3 | BSD license (see LICENSE.txt for details), Copyright (c) 2000-2022, ReportLab Inc. | `LICENSE.txt` |
| `safehttpx` | 0.1.7 | License :: OSI Approved :: MIT License | `LICENSE` |
| `semantic-version` | 2.10.0 | BSD | `LICENSE` |
| `shapely` | 2.2.0 | BSD-3-Clause | `LICENSE.txt`, `LICENSE_GEOS`, `LICENSE_win32` |
| `shellingham` | 1.5.4 | ISC License | `LICENSE` |
| `shiboken6` | 6.12.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | `LGPL-3.0-only.txt`, `GPL-3.0-only.txt`, `LicenseRef-Qt-Commercial.txt` |
| `sniffio` | 1.3.1 | MIT OR Apache-2.0 | `LICENSE`, `LICENSE.APACHE2`, `LICENSE.MIT` |
| `soupsieve` | 4.1.4 | MIT | `LICENSE.md` |
| `starlette` | 1.10.0 | BSD-3-Clause | `LICENSE.md` |
| `sympy` | 1.14.0 | BSD | `AUTHORS`, `LICENSE`, `LICENSE.txt` |
| `tinycss2` | 1.5.1 | License :: OSI Approved :: BSD License | `LICENSE` |
| `tokenizers` | 0.23.3 | License :: OSI Approved :: Apache Software License | —（仅元数据声明） |
| `tomlkit` | 0.14.0 | MIT | `LICENSE` |
| `tqdm` | 4.70.1 | MPL-2.0 AND MIT | `LICENCE` |
| `truststore` | 0.10.5 | MIT | `LICENSE` |
| `typer` | 0.29.3 | MIT | `LICENSE`, `LICENSE.txt` |
| `typing_extensions` | 4.16.0 | PSF-2.0 | `LICENSE` |
| `typing-inspection` | 0.4.5 | MIT | `LICENSE` |
| `tzdata` | 2026.6 | Apache-2.0 | `LICENSE`, `licenses/LICENSE_APACHE` |
| `urllib3` | 2.8.0 | MIT | `LICENSE.txt` |
| `uvicorn` | 0.56.0 | BSD-3-Clause | `LICENSE.md` |
| `watchfiles` | 1.3.0 | MIT | `LICENSE` |
| `wcwidth` | 0.9.6 | License :: OSI Approved :: MIT License | `LICENSE` |
| `webencodings` | 0.6.1 | License :: OSI Approved :: BSD License | `LICENSE` |
| `win32_setctime` | 1.2.1 | MIT license | `LICENSE` |
| `xlsxwriter` | 3.3.5 | BSD-2-Clause | `LICENSE.txt` |
| `ziafont` | 0.11 | MIT | `LICENSE.txt` |
| `ziamath` | 0.13 | MIT | `LICENSE.txt` |

## DeTars 环境 `pii-env/`（23 个传递依赖 + 12 个直接依赖一份计；按发行包元数据整理，包名按 PEP 503 规范化排序）

| 包 | 版本 | 声明许可（元数据） | 归档的许可原文（相对包目录） |
|---|---|---|---|
| `anyio` | 4.16.0 | MIT | `LICENSE` |
| `click` | 8.5.1 | BSD-3-Clause | `LICENSE.txt` |
| `colorama` | 0.4.6 | License :: OSI Approved :: BSD License | `LICENSE.txt` |
| `detars-pii` | 3.1.1 | Apache-2.0 | `LICENSE`, `NOTICE` |
| `filelock` | 4.5.3 | MIT | `LICENSE` |
| `flatbuffers` | 26.12.11 | Apache 2.0 | `LICENSE` |
| `fsspec` | 2026.9.0 | BSD-3-Clause | `LICENSE` |
| `h11` | 0.16.0 | MIT | `LICENSE.txt` |
| `hf-xet` | 1.8.2 | Apache-2.0 | `LICENSE` |
| `httpcore2` | 2.18.1 | BSD-3-Clause | `LICENSE.md` |
| `httpx2` | 2.18.1 | BSD-3-Clause | `LICENSE.md` |
| `huggingface_hub` | 2.7.0 | Apache-2.0 | `LICENSE` |
| `idna` | 3.22 | BSD-3-Clause | `LICENSE.md` |
| `numpy` | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | `LICENSE`, `LICENSE-2.txt`, `LICENSE.md`, `LICENSE.txt`, `numpy/_core/include/numpy/libdivide/LICENSE.txt`, `numpy/_core/src/common/pythoncapi-compat/COPYING`, `numpy/_core/src/highway/LICENSE`, `numpy/_core/src/multiarray/dragon4_LICENSE.txt`, `numpy/_core/src/npysort/x86-simd-sort/LICENSE.md`, `numpy/_core/src/umath/svml/LICENSE`, `numpy/fft/pocketfft/LICENSE.md`, `numpy/linalg/lapack_lite/LICENSE.txt`, `numpy/ma/LICENSE`, `numpy/random/LICENSE.md`, `numpy/random/src/distributions/LICENSE.md`, `numpy/random/src/mt19937/LICENSE.md`, `numpy/random/src/pcg64/LICENSE.md`, `numpy/random/src/philox/LICENSE.md`, `numpy/random/src/sfc64/LICENSE.md`, `numpy/random/src/splitmix64/LICENSE.md` |
| `onnxruntime` | 1.32.0 | MIT License | `LICENSE` |
| `packaging` | 26.4 | Apache-2.0 OR BSD-2-Clause | `LICENSE`, `LICENSE.APACHE`, `LICENSE.BSD` |
| `protobuf` | 7.37.0 | BSD-3-Clause | `LICENSE` |
| `PyYAML` | 6.0.4 | MIT | `LICENSE` |
| `regex` | 2026.12.10 | Apache-2.0 AND CNRI-Python | `LICENSE.txt` |
| `sentencepiece` | 0.2.3 | Apache-2.0 | —（仅元数据声明） |
| `tqdm` | 4.70.1 | MPL-2.0 AND MIT | `LICENCE` |
| `truststore` | 0.10.5 | MIT | `LICENSE` |
| `typing_extensions` | 4.16.0 | PSF-2.0 | `LICENSE` |
