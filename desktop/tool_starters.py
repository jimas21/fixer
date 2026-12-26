"""Known tools and where their makers publish them (12-25). Data only; fixer_tools.py reads it, and the chat may keep it up to date.

An address here gets no rights by standing here: which addresses count as a tool's own is OFFICIAL in fixer_tools.py, which only
the owner changes. All of them are portable: unpacked into tools, nothing set up in Windows, no administrator rights.

  from       github: a release of `repo`, the file whose whole name fits `file`. node, rust: their own lists of versions
  version    "" = the newest (Node: the newest long-term one), else a release's tag, "v24.11.0" for Node, "1.91.0" for Rust
  names      other words for it
  program    what is asked for its version, and how (`ask`)
  path       its folders that go on PATH
  skip       what of the archive is left out
  sum        where its checksum comes from
  is         "engine": a chat engine, not a tool. place puts it with those (fixer_engines.py knows how it is started)
  with       other files of the same release that it needs, fetched with it (llama.cpp keeps NVIDIA's libraries apart)
  nightly    the newest release holds only this file, which names the release with the builds (llama.cpp: b<number>)"""

STARTERS = {
    "git": {"names": ["bash", "git bash", "git-bash", "git for windows"], "from": "github", "repo": "git-for-windows/git", "version": "",
            "file": r"Git-[\d.]+-64-bit\.tar\.bz2", "program": "cmd/git.exe", "ask": "--version", "path": ["cmd", "bin"],
            "skip": r"(?:\./)?(?:dev/|proc/|etc/mtab$)",
            "sum": "GitHub's list of the release"},
    "node": {"names": ["nodejs", "node.js", "npm"], "from": "node", "version": "", "program": "node.exe", "ask": "--version", "path": ["."],
             "sum": "SHASUMS256.txt beside it on nodejs.org"},
    "uv": {"names": ["uvx"], "from": "github", "repo": "astral-sh/uv", "version": "", "file": r"uv-x86_64-pc-windows-msvc\.zip",
           "program": "uv.exe", "ask": "--version", "path": ["."], "sum": "GitHub's list of the release"},
    "python": {"names": ["python3", "pip"], "from": "github", "repo": "astral-sh/python-build-standalone", "version": "",
               "file": r"cpython-3\.13\.\d+\+\d+-x86_64-pc-windows-msvc-install_only_stripped\.tar\.gz", "program": "python.exe", "ask": "--version",
               "path": [".", "Scripts"], "sum": "GitHub's list of the release"},
    "ffmpeg": {"names": ["ffprobe"], "from": "github", "repo": "GyanD/codexffmpeg", "version": "", "file": r"ffmpeg-[\d.]+-essentials_build\.zip",
               "program": "bin/ffmpeg.exe", "ask": "-version", "path": ["bin"], "sum": "GitHub's list of the release"},
    "gcc": {"names": ["mingw", "mingw-w64", "g++", "c compiler", "c++ compiler", "winlibs"], "from": "github", "repo": "brechtsanders/winlibs_mingw",
            "version": "", "file": r"winlibs-x86_64-posix-seh-gcc-[\d.]+-mingw-w64(?:ucrt|msvcrt)-[\d.]+-r\d+\.zip", "program": "bin/gcc.exe",
            "ask": "--version", "path": ["bin"], "sum": "GitHub's list of the release"},
    "rust": {"names": ["rustc", "cargo", "rustup"], "from": "rust", "version": "", "target": "x86_64-pc-windows-gnu", "program": "bin/rustc.exe",
             "ask": "--version", "path": ["bin"], "skip": r"[^/]+/rust-docs[^/]*/", "sum": "Rust's own list of the release (channel-rust-stable.toml)"},
    # Its list, file names and flags were looked at live on 12-26; nothing was downloaded. The CUDA 13 build, as Basalt runs on CUDA 13
    # here. Since 1.x the builds are prereleases of their own, so "latest" has none of them
    "llama.cpp": {"names": ["llamacpp", "llama cpp", "llama-server", "llama server", "llama"], "is": "engine", "from": "github", "repo": "ggml-org/llama.cpp",
                  "version": "", "file": r"llama-b\d+-bin-win-cuda-13(?:\.\d+)?-x64\.zip", "with": [r"cudart-llama-bin-win-cuda-13(?:\.\d+)?-x64\.zip"],
                  "program": "llama-server.exe", "ask": "--version", "path": ["."], "nightly": "nightly-tag.txt", "sum": "GitHub's list of the release"},
}
