"""Short-lived features for optional calibration. No images or raw landmarks are stored."""
import math


def eye_features(points, shapes, yaw, pitch):
    if len(points) < 478 or max(shapes.get("eyeBlinkLeft", 0), shapes.get("eyeBlinkRight", 0)) > .35:
        return None

    def eye(a, b, upper, lower, iris):
        left, right = sorted((points[a], points[b]), key=lambda p: p.x)
        width = right.x - left.x
        height = points[lower].y - points[upper].y
        if width < .023 or height < .006:
            return None
        return ((right.x - points[iris].x) / width,
                (points[iris].y - points[upper].y) / height)

    a = eye(33, 133, 159, 145, 468)
    b = eye(362, 263, 386, 374, 473)
    if not a or not b or abs(a[0]-b[0]) > .21 or abs(a[1]-b[1]) > .31:
        return None
    if not all(-.1 < value < 1.1 for value in (*a, *b)):
        return None
    # A separate direction estimate from the pretrained blendshape head.
    def mean(first, second):
        return (shapes.get(first, 0) + shapes.get(second, 0)) / 2

    horizontal = mean("eyeLookOutRight", "eyeLookInLeft") - mean("eyeLookInRight", "eyeLookOutLeft")
    vertical = mean("eyeLookDownLeft", "eyeLookDownRight") - mean("eyeLookUpLeft", "eyeLookUpRight")
    values = [(a[0]+b[0])/2, (a[1]+b[1])/2, yaw, pitch, horizontal, vertical,
              points[1].x, points[1].y, abs(points[454].x - points[234].x)]
    if all(math.isfinite(v) for v in values):
        return [round(float(v), 5) for v in values]
    return None


def gaze_features(analysis):
    """Return normalized crop bounds only alongside a usable eye measurement."""
    eyes, box = analysis.get("eyes"), analysis.get("face_box")
    return [*eyes, *box] if eyes and box else None
