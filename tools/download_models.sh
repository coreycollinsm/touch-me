#!/bin/sh
# Download the original model files. No account needed. install.sh runs this for you,
# then converts the first two with tools/export_models.py and tools/export_subject.py.
# Usage: download_models.sh [faces] [subject] [speech]   (all if you name none)
set -e
cd "$(dirname "$0")/.."
[ $# -gt 0 ] || set -- faces subject speech
get() { echo "  $1"; curl -fL --retry 3 --progress-bar -o "$1" "$2"; }
# Only files that match their known fingerprints are used.
check() { grep "$@" tools/models.sha256 | shasum -a 256 -c; }

for which in "$@"; do
    case "$which" in
    faces)
        mkdir -p models/upstream
        abpn=https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch/resolve/master
        mediapipe=https://storage.googleapis.com/mediapipe-models
        get models/upstream/pytorch_model.pt "$abpn/pytorch_model.pt"
        get models/upstream/joint_20210926.pth "$abpn/joint_20210926.pth"
        get models/face_landmarker.task "$mediapipe/face_landmarker/face_landmarker/float16/latest/face_landmarker.task"
        get models/selfie_multiclass.tflite "$mediapipe/image_segmenter/selfie_multiclass_256x256/float32/latest/selfie_multiclass_256x256.tflite"
        check -v -e birefnet -e speech
        ;;
    subject)
        mkdir -p models/upstream/birefnet
        birefnet=https://huggingface.co/ZhengPeng7/BiRefNet_lite/resolve/2ae66b9b0d60c56f52edeb37328a1fa5e425bfcc
        for file in birefnet.py BiRefNet_config.py model.safetensors; do
            get "models/upstream/birefnet/$file" "$birefnet/$file"
        done
        check birefnet
        ;;
    speech)
        mkdir -p models/upstream/speech
        parakeet=https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx/resolve/14bad591109f9512ad41f964d38c55b3c5d4a67e
        for file in config.json vocab.txt decoder_joint-model.int8.onnx encoder-model.int8.onnx; do
            get "models/upstream/speech/$file" "$parakeet/$file"
        done
        check speech
        # Moved into place only when complete, so a stopped download is never mistaken for a model.
        mkdir -p models/speech
        mv -f models/upstream/speech/* models/speech/
        ;;
    esac
done
