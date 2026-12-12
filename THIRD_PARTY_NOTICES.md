# Third-party notices

The active runtime contains Codex CLI 0.177.3 and its code-mode host built from
OpenAI's `rust-v0.177.3` source with the included `LOCAL_PATCHES.patch`.
Codex is licensed under Apache-2.0 (see `LICENSES/Apache-2.0.txt`).
The same source tree supplies the standalone exec server and bubblewrap.
The upstream package builder verifies the ripgrep download. The upstream
licenses for these components apply.

The bundled uv and uvx 0.13.7 are distributed under MIT OR Apache-2.0.
Git 2.55.0 is distributed under GPL-2.0. The active runtime includes its
license and the corresponding unmodified source archive under
`codex-resources/git/COPYING` and `codex-resources/git/SOURCE.tar.xz`.
Build configuration and provenance are recorded in the runtime's `BUILD_INFO.md`.

Python 3.10 uses the bundled, unmodified Tomli 2.0.1 sources in
`lib/_vendor/tomli` to parse TOML without installing dependencies. Python 3.11+
uses its standard library `tomllib`. Tomli is MIT-licensed; see
`LICENSES/tomli-LICENSE-MIT.txt` and https://github.com/hukkin/tomli/tree/2.0.1.

Upstream source and license materials:

- https://github.com/openai/codex/tree/rust-v0.177.3
- https://github.com/BurntSushi/ripgrep
- https://github.com/containers/bubblewrap
- https://github.com/astral-sh/uv/tree/0.13.7
- https://www.kernel.org/pub/software/scm/git/git-2.55.0.tar.xz
