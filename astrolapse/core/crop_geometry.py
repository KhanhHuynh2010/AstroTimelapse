"""Crop rectangle geometry in normalized frame coordinates.

A crop is (left, top, width, height) with every value a fraction of the frame
width or height, so one crop applies unchanged to a reduced preview and to the
full-resolution source. Shapes are given as a pixel aspect ratio
(width / height); on a W x H frame that is ``ratio * H / W`` in normalized units.
"""
# Crop shapes offered in the viewer (pixel width / height). "original" keeps
# the frame's own shape and only moves/scales the region.
CROP_ASPECTS = {"16:9": 16 / 9, "9:16": 9 / 16, "4:3": 4 / 3, "3:2": 3 / 2, "1:1": 1.0,
                "4:5": 4 / 5, "21:9": 21 / 9, "2.39:1": 2.39}
CROP_ASPECT_NAMES = frozenset(CROP_ASPECTS) | {"", "original"}
# Smallest crop side accepted in settings, as a fraction of the frame.
MIN_CROP_FRACTION = 0.02


def aspect_ratio(name, frame_size):
    """Pixel width/height of a named crop shape; "original" is the frame's own shape."""
    if name == "original":
        width, height = frame_size
        return width / height
    return CROP_ASPECTS[name]


def normalized_ratio(ratio, frame_size):
    """Normalized width/height of a crop with pixel aspect ``ratio`` on this frame."""
    width, height = frame_size
    return ratio * height / width


def largest_crop(ratio_n, center=(0.5, 0.5)):
    """Largest crop of normalized shape ratio_n, centred on center as far as the frame allows."""
    width = min(1.0, ratio_n)
    height = width / ratio_n
    if height > 1.0:
        height, width = 1.0, ratio_n
    return _place(center[0] - width / 2, center[1] - height / 2, width, height)


def _place(left, top, width, height):
    """Shift a crop of this size so it lies inside the frame."""
    left = min(max(left, 0.0), 1.0 - width)
    top = min(max(top, 0.0), 1.0 - height)
    return (max(0.0, left), max(0.0, top), width, height)


def move_crop(rect, dx, dy):
    left, top, width, height = rect
    return _place(left + dx, top + dy, width, height)


def resize_crop(anchor, point, ratio_n, minimum=MIN_CROP_FRACTION * 2.5):
    """Crop with one corner fixed at anchor and the opposite corner following point.

    The shape stays ratio_n; the size follows whichever axis the pointer moved
    further and stops at the frame edge.
    """
    ax, ay = anchor
    sign_x = 1.0 if point[0] >= ax else -1.0
    sign_y = 1.0 if point[1] >= ay else -1.0
    width = max(abs(point[0] - ax), abs(point[1] - ay) * ratio_n)
    room_x = 1.0 - ax if sign_x > 0 else ax
    room_y = 1.0 - ay if sign_y > 0 else ay
    width = min(width, room_x, room_y * ratio_n)
    # Minimum on the shorter side, never more than the room available.
    smallest = min(minimum * max(1.0, ratio_n), room_x, room_y * ratio_n)
    width = max(width, smallest)
    height = width / ratio_n
    left = ax if sign_x > 0 else ax - width
    top = ay if sign_y > 0 else ay - height
    return _place(left, top, width, height)


def reshape_crop(rect, ratio_n):
    """The largest crop of a new shape centred where rect was (or the frame centre)."""
    if rect is None:
        return largest_crop(ratio_n)
    left, top, width, height = rect
    return largest_crop(ratio_n, (left + width / 2, top + height / 2))
