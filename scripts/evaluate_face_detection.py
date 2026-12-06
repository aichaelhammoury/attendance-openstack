"""Generate T23 previews and score manually annotated group photos."""

import argparse
import csv
import json
from pathlib import Path

import cv2

from detect_faces import detect_faces
from face_features import decode_image


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/facer-classroom/data/sessions"
OUTPUT = ROOT / "results/sprint05"


def iou(first, second):
    x, y, width, height = first
    u, v, other_width, other_height = second
    intersection = max(0, min(x + width, u + other_width) - max(x, u)) * max(
        0, min(y + height, v + other_height) - max(y, v)
    )
    return intersection / (width * height + other_width * other_height - intersection)


def match_boxes(detections, references, threshold):
    """Find a maximum one-to-one matching among pairs meeting the IoU threshold."""
    choices = []
    for box in detections:
        scores = sorted(((iou(box, ref), index) for index, ref in enumerate(references)), reverse=True)
        choices.append([index for score, index in scores if score >= threshold])
    matches = {}

    def assign(detection, seen):
        for reference in choices[detection]:
            if reference in seen:
                continue
            seen.add(reference)
            if reference not in matches or assign(matches[reference], seen):
                matches[reference] = detection
                return True
        return False

    for detection in range(len(detections)):
        assign(detection, set())
    return len(matches)


def draw_preview(image, detections, destination):
    preview = image.copy()
    scale = max(0.6, image.shape[1] / 2800)
    thickness = max(2, round(2 * scale))
    for number, result in enumerate(detections, 1):
        x, y, width, height = result["bbox"]
        left, top = max(0, round(x)), max(0, round(y))
        right = min(image.shape[1] - 1, round(x + width))
        bottom = min(image.shape[0] - 1, round(y + height))
        text = f"#{number:02d}  {result['confidence']:.2f}"
        (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)
        tx = max(0, min(left, image.shape[1] - tw - 8))
        ty = max(th + 4, top - baseline - 4)
        color = (90, 245, 130)
        cv2.rectangle(preview, (left, top), (right, bottom), color, thickness)
        cv2.rectangle(preview, (tx, ty - th - 4), (tx + tw + 8, ty + baseline), (24, 24, 24), -1)
        cv2.putText(preview, text, (tx + 4, ty), cv2.FONT_HERSHEY_SIMPLEX,
                    scale, color, thickness, cv2.LINE_AA)
    success, contents = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not success:
        raise RuntimeError(f"Encodage impossible : {destination.name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(contents.tobytes())


def load_annotations(path):
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def annotate(photo, name, annotations, path):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    from matplotlib.widgets import RectangleSelector

    image = decode_image(photo.read_bytes())
    height, width = image.shape[:2]
    record = annotations[name]
    boxes = list(record["boxes"])
    fig, axis = plt.subplots(figsize=(13, 8))
    axis.imshow(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), extent=(0, width, height, 0))
    axis.set_title(f"{name} · Glisser pour tracer | Retour arrière : annuler | Entrée : valider")
    overlay = []

    def redraw():
        for patch in overlay:
            patch.remove()
        overlay.clear()
        for x, y, w, h in boxes:
            overlay.append(axis.add_patch(Rectangle((x, y), w, h, fill=False, ec="lime", lw=1.4)))
        axis.set_xlabel(f"{len(boxes)} boîtes manuelles · fermer sans sauvegarder pour annuler")
        fig.canvas.draw_idle()

    def select(start, end):
        if fig.canvas.toolbar and fig.canvas.toolbar.mode:
            return
        left, right = sorted(round(max(0, min(width, event.xdata))) for event in (start, end))
        top, bottom = sorted(round(max(0, min(height, event.ydata))) for event in (start, end))
        if right > left and bottom > top:
            boxes.append([left, top, right - left, bottom - top])
            redraw()

    def keypress(event):
        if event.key == "backspace" and boxes:
            boxes.pop()
            redraw()
        elif event.key == "enter":
            record.update(complete=True, boxes=boxes)
            path.write_text(json.dumps(annotations, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            plt.close(fig)

    selector = RectangleSelector(axis, select, button=[1], minspanx=1, minspany=1)
    fig.canvas.mpl_connect("key_press_event", keypress)
    redraw()
    if plt.get_backend().lower() == "agg":
        raise RuntimeError("Un backend graphique Matplotlib (par exemple TkAgg) est nécessaire.")
    plt.show()
    selector.disconnect_events()


def score(row, boxes, annotation, threshold, image):
    if not annotation or annotation.get("complete") is not True:
        return row
    references = annotation["boxes"]
    for box in references:
        if (len(box) != 4 or not all(isinstance(value, (int, float)) for value in box)
                or not (0 <= box[0] < image.shape[1] and 0 <= box[1] < image.shape[0]
                        and 0 < box[2] <= image.shape[1] - box[0]
                        and 0 < box[3] <= image.shape[0] - box[1])):
            raise ValueError(f"Boîte manuelle invalide : {row['photo']}")
    tp = match_boxes(boxes, references, threshold)
    return row | {"visible": len(references), "tp": tp, "fn": len(references) - tp,
                  "fp": len(boxes) - tp, "precision": ratio(tp, len(boxes)),
                  "recall": ratio(tp, len(references))}


def ratio(numerator, denominator):
    return round(numerator / denominator, 6) if denominator else ""


def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def summarize(rows):
    summary = []
    for session in sorted({row["session"] for row in rows}):
        for configuration in ("A", "B"):
            group = [row for row in rows if (row["session"], row["configuration"]) == (session, configuration)]
            validated = [row for row in group if "tp" in row]
            result = {"session": session, "configuration": configuration, "photos": len(group),
                      "photos_annotees": len(validated), "detections": sum(row["detections"] for row in group)}
            if len(group) == len(validated):
                for field in ("visible", "tp", "fn", "fp"):
                    result[field] = sum(row[field] for row in validated)
                result["precision"] = ratio(result["tp"], result["tp"] + result["fp"])
                result["recall"] = ratio(result["tp"], result["tp"] + result["fn"])
            summary.append(result)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iou", type=float, default=0.5)
    parser.add_argument("--b-size", type=int, default=30)
    parser.add_argument("--b-confidence", type=float, default=0.75)
    parser.add_argument("--no-previews", action="store_true")
    parser.add_argument("--annotate", metavar="LNXX/PHOTO.png")
    args = parser.parse_args()
    if not 0 < args.iou <= 1:
        parser.error("--iou doit être dans ]0, 1].")
    if args.b_size < 1 or not 0 <= args.b_confidence <= 1:
        parser.error("Configuration B invalide.")
    photos = sorted(DATA.glob("LN0[1-5]/*.png"))
    if len(photos) != 27:
        parser.error(f"27 photos attendues, {len(photos)} trouvées.")
    annotation_path = OUTPUT / "annotations/reference.json"
    annotation_path.parent.mkdir(parents=True, exist_ok=True)
    names = [photo.relative_to(DATA).as_posix() for photo in photos]
    if not annotation_path.exists():
        template = {name: {"complete": False, "boxes": [], "notes": ""} for name in names}
        annotation_path.write_text(json.dumps(template, indent=2) + "\n", encoding="utf-8")
    annotations = load_annotations(annotation_path)
    if args.annotate:
        if args.annotate not in names:
            parser.error("Choisir un nom exact d’une photo des séances LN01 à LN05.")
        annotations.setdefault(args.annotate, {"complete": False, "boxes": [], "notes": ""})
        annotate(DATA / args.annotate, args.annotate, annotations, annotation_path)
        return
    rows = []
    for photo, name in zip(photos, names):
        image = decode_image(photo.read_bytes())
        for configuration, size, confidence in (("A", 20, 0.6), ("B", args.b_size, args.b_confidence)):
            detected = detect_faces(image, size, confidence)
            if not args.no_previews:
                directory = OUTPUT if configuration == "A" else OUTPUT / "comparison/B"
                draw_preview(image, detected, directory / photo.parent.name / f"{photo.stem}_{configuration}.jpg")
            row = {"session": photo.parent.name, "photo": name, "configuration": configuration,
                   "min_face_size": size, "confidence_threshold": confidence, "iou_threshold": args.iou,
                   "detections": len(detected)}
            rows.append(score(row, [item["bbox"] for item in detected], annotations.get(name), args.iou, image))
        print(f"{name}: A={rows[-2]['detections']}, B={rows[-1]['detections']}", flush=True)
    metrics = ("visible", "tp", "fn", "fp", "precision", "recall")
    write_csv(OUTPUT / "metrics.csv", rows,
              ("session", "photo", "configuration", "min_face_size", "confidence_threshold",
               "iou_threshold", "detections", *metrics))
    write_csv(OUTPUT / "session_summary.csv", summarize(rows),
              ("session", "configuration", "photos", "photos_annotees", "detections", *metrics))


if __name__ == "__main__":
    main()
