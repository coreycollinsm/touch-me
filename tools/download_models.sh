#!/bin/sh
# Download the model files. No account needed. Then run tools/export_models.py once
# in an environment with torch, onnx, onnxscript, onnxruntime and numpy.
set -e
cd "$(dirname "$0")/.."
mkdir -p models/upstream
abpn=https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch/resolve/master
mediapipe=https://storage.googleapis.com/mediapipe-models
curl -fL -o models/upstream/pytorch_model.pt "$abpn/pytorch_model.pt"
curl -fL -o models/upstream/joint_20210926.pth "$abpn/joint_20210926.pth"
curl -fL -o models/face_landmarker.task "$mediapipe/face_landmarker/face_landmarker/float16/latest/face_landmarker.task"
curl -fL -o models/selfie_multiclass.tflite "$mediapipe/image_segmenter/selfie_multiclass_256x256/float32/latest/selfie_multiclass_256x256.tflite"
shasum -a 256 -c tools/models.sha256
