# NVDA Controller Client 2026.3 (API 3.0), Windows x64

Copyright NV Access Limited and contributors. The unmodified shared library is licensed under LGPL 2.1; see LICENSE.txt and UPSTREAM_README.md. This program loads it dynamically only as an optional legacy fallback when manually installed; you may replace it with an ABI-compatible x64 controller client. NVDA itself must already be running. No NVDA installation or settings are changed.

**Bundling status:** Prism (`prismatoid`) is the default speech backend. Neither `nvdaControllerClient.dll` nor `nvda-2026.3-source.tar.gz` is bundled in this repository or in default portable releases. This directory is retained only for documentation and optional manual fallback.

Binary download: https://download.nvaccess.org/releases/2026.3/nvda_2026.3_controllerClient.zip

Download SHA256: e38a00689eab422f13aaed9aaaacdd3ae96411643b6f2f5fbf86222660ac7938

nvdaControllerClient.dll SHA256: 7ef3aaa056c8b3b37db9f8cd82da94ad6254f1726184f5fc17d8c90510f54908

The original DLL's Authenticode signature was verified as Valid on the development PC when these hashes were recorded. No modifications were made to the DLL.

Complete corresponding upstream LGPL 2.1 source and build instructions can be obtained directly from NV Access at https://codeload.github.com/nvaccess/nvda/tar.gz/refs/tags/release-2026.3 (release commit 7eb1738dd1556775145453fdd8b6b7ca6b397693). Extract the archive and follow its developer/build instructions; the controller target is `scons source client`. Build tools and SDKs are separate prerequisites.

Corresponding source archive SHA256: 3522aa927c7824c7d11aac297524bedf9ad219cd2b493aa0f4fdbfa43888da1f
