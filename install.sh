#!/bin/sh
# Sets up touchme in this folder and adds the command to your PATH.
# Safe to run again, for example after moving the folder.
set -e
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"

say() { printf '\n%s\n' "$1"; }
stop() { printf '\n%s\n' "$1" >&2; exit 1; }

[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] ||
    stop "touchme currently needs a Mac with Apple silicon (M1 or newer)."
macos="$(sw_vers -productVersion)"
[ "${macos%%.*}" -ge 15 ] ||
    stop "touchme needs macOS 15 (Sequoia) or newer. This Mac has macOS $macos."
case "$here" in *[:\"\$\`\\]*) stop "Please move this folder somewhere without : \" \$ \` or \\ in its path." ;; esac

# 1. Helper programs
missing=""
command -v uv >/dev/null || missing="$missing uv"
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || missing="$missing ffmpeg"
if [ -n "$missing" ]; then
    command -v brew >/dev/null ||
        stop "Homebrew is needed to install:$missing. Get it at https://brew.sh, then run this again."
    printf 'touchme needs:%s. Install with Homebrew? [Y/n] ' "$missing"
    read -r answer || answer=n
    case "$answer" in [Nn]*) stop "Nothing was installed." ;; esac
    brew install $missing
fi

# 2. Python libraries, kept inside this folder
say "Installing libraries..."
uv sync --frozen --no-dev

# 3. AI models, also kept inside this folder
if [ ! -f models/abpn_retouch.onnx ] || [ ! -f models/abpn_blemish.onnx ] ||
    [ ! -f models/face_landmarker.task ] || [ ! -f models/selfie_multiclass.tflite ]; then
    say "Downloading AI models (about 300 MB, one time only)..."
    sh tools/download_models.sh
    say "Preparing AI models..."
    uv run --no-project --isolated --python 3.12 --with torch --with onnx --with onnxscript \
        --with onnxruntime --with numpy python -W ignore tools/export_models.py
    rm -rf models/upstream
fi

# 4. The command
chmod +x bin/touchme
# Downloaded zips are marked as quarantined, which can stop the command from opening.
xattr -d com.apple.quarantine bin/touchme 2>/dev/null || true
case "${SHELL:-/bin/zsh}" in
    */bash) profile="$HOME/.bash_profile" ;;
    */fish) profile="" ;;
    *) profile="${ZDOTDIR:-$HOME}/.zshrc" ;;
esac
if [ -z "$profile" ]; then
    say "Add this folder to your PATH to finish: $here/bin"
    exit 0
fi
line="export PATH=\"$here/bin:\$PATH\" # touchme"
if ! grep -qxF "$line" "$profile" 2>/dev/null; then
    if grep -q '# touchme$' "$profile" 2>/dev/null; then
        # The folder moved: replace our old line, leave everything else alone.
        cp "$profile" "$profile.before-touchme"
        grep -v '# touchme$' "$profile.before-touchme" > "$profile" || true
    fi
    printf '\n%s\n' "$line" >> "$profile"
fi

say "Done! Open a new Terminal window, then type:

    touchme

That opens the interface in your browser. To skip it, use: touchme path/to/video.mov"
