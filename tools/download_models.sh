#!/bin/sh
# Download the original model files. No account needed. install.sh runs this for you,
# then converts them with tools/export_models.py.
set -e
cd "$(dirname "$0")/.."
mkdir -p models/upstream
abpn=https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch/resolve/master
mediapipe=https://storage.googleapis.com/mediapipe-models
get() { echo "  $1"; curl -fL --retry 3 --progress-bar -o "$1" "$2"; }
get models/upstream/pytorch_model.pt "$abpn/pytorch_model.pt"
get models/upstream/joint_20210926.pth "$abpn/joint_20210926.pth"
get models/face_landmarker.task "$mediapipe/face_landmarker/face_landmarker/float16/latest/face_landmarker.task"
get models/selfie_multiclass.tflite "$mediapipe/image_segmenter/selfie_multiclass_256x256/float32/latest/selfie_multiclass_256x256.tflite"
shasum -a 256 -c tools/models.sha256
