#!/usr/bin/env bash
# Shows the toolchain, installs XcodeGen, and makes sure Xcode 26's separately shipped Metal toolchain is
# present (MLX compiles Metal shaders during the build).
set -euo pipefail
# Use the newest Xcode of the chosen major version on the runner. XCODE_MAJOR is a repo variable (default 26).
# Apple, 11-17: from April 2027 uploads need the iOS 27 SDK, so set XCODE_MAJOR=27 before then (a variable, not
# a code change).
major="${XCODE_MAJOR:-26}"
if ! xcodebuild -version | grep -q "^Xcode ${major}"; then
  x=$(ls -d /Applications/Xcode_${major}*.app 2>/dev/null | sort -V | tail -1 || true)
  [ -n "$x" ] || { echo "::error::No Xcode ${major} on this runner."; exit 1; }
  sudo xcode-select -s "$x/Contents/Developer"
fi
sw_vers
xcodebuild -version
xcodebuild -showsdks | grep -i 'iOS ' || true
# 12-23: XcodeGen from its maker's own release, checked by its fingerprint. Homebrew has no ready-built XcodeGen for
# the Intel Macs any more and compiled it from source in every build: 6 minutes on a good night, and on 12-23 over
# 35 minutes, past the job's limit, twice in a row. New version: change both lines (the fingerprint is the asset's
# "digest" in the release, e.g. gh api repos/yonaskolb/XcodeGen/releases/latest).
XG_VERSION="2.49.1"
XG_SHA256="85a9fc411a8d0c1679093b9cd56f6cc4d6b360758eb8a0819cc730e10730f63b"
xg_dir="${RUNNER_TEMP:-/tmp}"
if curl -fsSL --retry 3 -o "$xg_dir/xcodegen.zip" "https://github.com/yonaskolb/XcodeGen/releases/download/${XG_VERSION}/xcodegen.zip" \
   && echo "${XG_SHA256}  $xg_dir/xcodegen.zip" | shasum -a 256 -c - \
   && unzip -q -o "$xg_dir/xcodegen.zip" -d "$xg_dir" \
   && "$xg_dir/xcodegen/bin/xcodegen" --version; then
  echo "$xg_dir/xcodegen/bin" >> "${GITHUB_PATH:-/dev/null}"
else
  echo "::warning::XcodeGen's own download did not work here; installing it with Homebrew instead (slow on the Intel Macs)."
  brew install xcodegen || { brew update && brew install xcodegen; }
fi
xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -n 3 || echo "MetalToolchain download skipped (may already be installed)."
