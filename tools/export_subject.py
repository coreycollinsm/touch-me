"""One-off: convert BiRefNet (lite), which finds the subject, to ONNX in models/.

Apple's Core ML can't run a few of the network's steps, so those are rewritten here with
plainer ones that give the same numbers. The result is checked against the original.
"""

import os
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch
import torch.nn.functional as F
from safetensors.torch import load_file

MODELS = Path(__file__).resolve().parent.parent / "models"
UPSTREAM = MODELS / "upstream"
SIZE = 512
CLOSE = 1e-3  # largest difference allowed; masks go from 0 to 1

sys.path.insert(0, str(UPSTREAM))
from birefnet import birefnet  # noqa: E402  (downloaded, and checked by download_models.sh)


def window_partition(x, size):
    _, height, width, depth = map(int, x.shape)
    x = x.reshape(height // size, size, width // size, size, depth)
    return x.permute(0, 2, 1, 3, 4).reshape(-1, size, size, depth)


def window_reverse(windows, size, height, width):
    height, width, depth = int(height), int(width), int(windows.shape[-1])
    x = windows.reshape(height // size, width // size, size, size, depth)
    return x.permute(0, 2, 1, 3, 4).reshape(1, height, width, depth)


def image2patches(image, grid_h=2, grid_w=2, patch_ref=None, transformation=None):
    _, depth, height, width = map(int, image.shape)
    h, w = int(patch_ref.shape[-2]), int(patch_ref.shape[-1])
    down, across = height // h, width // w
    x = image.reshape(depth, down, h, across, w)
    return x.permute(0, 1, 3, 2, 4).reshape(1, depth * down * across, h, w)


def deform_conv2d(input, offset, weight, bias, padding, mask, stride):
    _, _, height, width = map(int, input.shape)
    tall, wide = weight.shape[2:]
    pad = padding if isinstance(padding, int) else padding[0]
    ys = torch.arange(height, dtype=torch.float32).view(1, height, 1).expand(1, height, width)
    xs = torch.arange(width, dtype=torch.float32).view(1, 1, width).expand(1, height, width)
    out = 0
    for i in range(tall):
        for j in range(wide):
            n = i * wide + j
            y = (ys + i - pad + offset[:, 2 * n]) * (2 / (height - 1)) - 1
            x = (xs + j - pad + offset[:, 2 * n + 1]) * (2 / (width - 1)) - 1
            moved = F.grid_sample(input, torch.stack([x, y], -1), mode="bilinear",
                                  padding_mode="zeros", align_corners=True)
            out = out + F.conv2d(moved * mask[:, n:n + 1], weight[:, :, i:i + 1, j:j + 1])
    return out if bias is None else out + bias.view(1, -1, 1, 1)


class Subject(torch.nn.Module):
    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, image):
        return self.net(image)[-1].sigmoid()


net = birefnet.BiRefNet()
missing = net.load_state_dict(load_file(str(UPSTREAM / "birefnet" / "model.safetensors")),
                              strict=False).missing_keys
if missing:
    sys.exit(f"The subject model is incomplete: {len(missing)} parts are missing.")
model = Subject(net).eval().float()

torch.manual_seed(1)
image = F.interpolate(torch.rand(1, 3, 16, 16), size=(SIZE, SIZE), mode="bilinear") * 4 - 2
with torch.no_grad():
    want = model(image).numpy()
birefnet.window_partition, birefnet.window_reverse = window_partition, window_reverse
birefnet.image2patches, birefnet.deform_conv2d = image2patches, deform_conv2d

unfinished = MODELS / "subject.part.onnx"
torch.onnx.export(model, (image,), str(unfinished), input_names=["image"],
                  output_names=["subject"], opset_version=17, dynamo=False,
                  do_constant_folding=True)
# Names the version Core ML prepares, so it is still found if the folder is moved.
ready = onnx.load(str(unfinished))
onnx.helper.set_model_props(ready, {"COREML_CACHE_KEY": "touchmesubject1"})
onnx.save(ready, str(unfinished))

got = ort.InferenceSession(str(unfinished), providers=["CPUExecutionProvider"]).run(
    None, {"image": image.numpy()})[0]
apart = float(np.abs(want - got).max())
print("subject.onnx max difference from PyTorch:", apart)
if apart > CLOSE:
    unfinished.unlink()
    sys.exit("The converted subject model doesn't match the original.")
os.replace(unfinished, MODELS / "subject.onnx")
