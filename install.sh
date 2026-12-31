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
faces="" subject="" speech=""
[ -f models/abpn_retouch.onnx ] && [ -f models/abpn_blemish.onnx ] &&
    [ -f models/face_landmarker.task ] && [ -f models/selfie_multiclass.tflite ] || faces=faces
[ -f models/subject.onnx ] || subject=subject
for file in config.json vocab.txt decoder_joint-model.int8.onnx encoder-model.int8.onnx; do
    [ -f "models/speech/$file" ] || speech=speech
done
if [ -n "$faces$subject$speech" ]; then
    say "Downloading AI models (up to 1.2 GB, one time only)..."
    sh tools/download_models.sh $faces $subject $speech
fi
if [ -n "$faces$subject" ]; then
    say "Converting AI models. This downloads some tools first, and can take a few minutes..."
    # These exact versions are known to work together. They aren't kept in this folder.
    set -- --no-project --isolated --python 3.12 --with torch==2.16.0 --with onnx==1.24.0 \
        --with onnxscript==0.7.2 --with onnxruntime==1.32.0 --with numpy==2.6.0
    [ -z "$faces" ] || uv run "$@" python -W ignore tools/export_models.py
    [ -z "$subject" ] || uv run "$@" --with torchvision==0.29.2 --with timm==1.0.32 \
        --with einops==0.8.2 --with kornia==0.10.0 --with transformers==5.27.1 \
        --with safetensors==0.8.0 python -W ignore tools/export_subject.py
fi
[ -z "$faces$subject$speech" ] || rm -rf models/upstream
say "Getting the models ready for this Mac (up to a minute the first time)..."
PYTHONPATH=src uv run --frozen --no-dev python -c \
    "from retouch.subject import prepare; prepare()" 2>/dev/null ||
    stop "The AI models could not be prepared. Delete the models folder here and run this again."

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
