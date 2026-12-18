"""Run the paper whitespace prompt on one rendered, non-exempt slide."""
import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core.providers import GeminiNativeProvider, OpenAICompatProvider, Request, extract_json
from release_config import service, backend


class ImageFirstProvider(OpenAICompatProvider):
    def _payload(self, request):
        payload = super()._payload(request)
        parts = payload["messages"][-1]["content"]
        parts.append(parts.pop(0))
        return payload


class GeminiImageFirstProvider(GeminiNativeProvider):
    def _payload(self, request):
        payload = super()._payload(request)
        parts = payload['contents'][0]['parts']
        parts.append(parts.pop(0))
        return payload


def validate_prediction(prediction):
    if not isinstance(prediction, dict) or prediction.get('label') not in ('NORMAL', 'ISSUE'):
        raise ValueError('Invalid whitespace label')
    defects = prediction.get('defects')
    if not isinstance(defects, list) or len(defects) > 8:
        raise ValueError('Invalid whitespace defects')
    for defect in defects:
        box = defect.get('bbox') if isinstance(defect, dict) else None
        if (not isinstance(box, list) or len(box) != 4
                or not all(type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1000 for v in box)
                or not (box[0] < box[2] and box[1] < box[3])):
            raise ValueError('Invalid whitespace box')
    if bool(defects) != (prediction['label'] == 'ISSUE'):
        raise ValueError('Whitespace label and boxes disagree')
    return [defect['bbox'] for defect in defects]



def detect(image):
    settings = json.loads((ROOT / "configs/paper-settings.json").read_text())["whitespace"]
    prompts = {k: (ROOT / "l3/whitespace/v4_1b" / (k + ".txt")).read_text() for k in ("system", "user")}
    request = Request(**prompts, images=[image.read_bytes()], **settings["settings"])
    transport = GeminiImageFirstProvider if backend("whitespace") == "gemini" else ImageFirstProvider
    prediction = extract_json(transport(**service("whitespace")).complete(request))
    validate_prediction(prediction)
    return prediction


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    prediction = detect(args.image)
    print(json.dumps(prediction, ensure_ascii=False))


if __name__ == "__main__":
    main()
