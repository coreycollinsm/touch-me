"""One-off: convert the ABPN checkpoints in models/upstream to ONNX in models/."""

import pickle
import types
from pathlib import Path

import torch

from abpn.detection_unet_in import DetectionUNet
from abpn.unet_deploy import UNet

MODELS = Path(__file__).resolve().parent.parent / "models"


ALLOWED = {
    ("collections", "OrderedDict"),
    ("torch._utils", "_rebuild_tensor_v2"),
    ("torch._utils", "_rebuild_parameter"),
    ("torch", "FloatStorage"),
    ("torch", "LongStorage"),
}


class TensorOnlyUnpickler(pickle.Unpickler):
    """Old-format checkpoints can't use weights_only, so refuse anything but tensors."""

    def find_class(self, module, name):
        if (module, name) not in ALLOWED:
            raise pickle.UnpicklingError(f"Refusing to load {module}.{name}")
        return super().find_class(module, name)


def _load(file, **kwargs):
    return TensorOnlyUnpickler(file, **kwargs).load()


SAFE_PICKLE = types.SimpleNamespace(
    __name__="safe_pickle", Unpickler=TensorOnlyUnpickler, load=_load)


def load(name):
    path = MODELS / "upstream" / name
    if torch.serialization._is_zipfile(open(path, "rb")):
        return torch.load(path, map_location="cpu", weights_only=True)
    return torch.load(path, map_location="cpu", weights_only=False, pickle_module=SAFE_PICKLE)


def export(net, size, output):
    net.eval()
    x = torch.rand(1, 3, size, size)
    torch.onnx.export(net, (x,), str(MODELS / output), input_names=["image"],
                      output_names=["out"], opset_version=17, dynamo=False)
    import numpy as np
    import onnxruntime as ort
    with torch.no_grad():
        want = net(x).numpy()
    got = ort.InferenceSession(str(MODELS / output)).run(None, {"image": x.numpy()})[0]
    print(output, "max difference from PyTorch:", float(np.abs(want - got).max()))


retouch = UNet(3, 3)
retouch.load_state_dict(load("pytorch_model.pt")["generator"])
export(retouch, 512, "abpn_retouch.onnx")

blemish = DetectionUNet(n_channels=3, n_classes=1)
blemish.load_state_dict(load("joint_20210926.pth")["detection_net"])
export(blemish, 768, "abpn_blemish.onnx")
