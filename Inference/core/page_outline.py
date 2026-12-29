"""Locate a light page on a small desk image, including partially hidden edges."""
from itertools import combinations

import cv2 as cv
import numpy as np


def ordered(points, shape):
    """Return a clockwise outline, starting at the corner nearest the top left."""
    height, width = shape
    if np.any(points < 3) or np.any(points >= np.array([width, height]) - 3):
        return None
    points = np.asarray(points, np.float32).reshape(4, 2)
    if not cv.isContourConvex(points):
        return None
    if cv.contourArea(points, oriented=True) < 0:
        points = points[::-1]
    return np.roll(points, -points.sum(axis=1).argmin(), axis=0).copy()


def _intersections(lines):
    # Evaluate the bounded set of four-line combinations in one NumPy pass.
    start, end = lines[:, :, 0], lines[:, :, 1]
    vectors = end - start
    lengths = np.linalg.norm(vectors, axis=2)
    directions = vectors / lengths[:, :, None]
    next_dirs = np.roll(directions, -1, axis=1)
    determinant = directions[:, :, 0] * next_dirs[:, :, 1] - directions[:, :, 1] * next_dirs[:, :, 0]
    valid = np.all(determinant > .69, axis=1) | np.all(determinant < -.69, axis=1)
    if not valid.any():
        return
    gap = np.roll(start, -1, axis=1) - start
    cross = gap[:, :, 0] * next_dirs[:, :, 1] - gap[:, :, 1] * next_dirs[:, :, 0]
    distance = cross[valid] / determinant[valid]
    corners = start[valid] + distance[:, :, None] * directions[valid]
    sides = np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2)
    # Adjacent borders must meet close to their visible ends.
    supported = (lengths[valid] >= .32 * sides) & (distance >= lengths[valid] - .10 * sides)
    supported &= distance <= 1.10 * sides
    usable = (sides.min(axis=1) >= .30 * sides.max(axis=1)) & supported.all(axis=1)
    yield from corners[usable]


def _support(mask, corners):
    # Check contrast on both sides of each proposed edge. A hand can hide
    # part of a border, but an edge inferred entirely from desk texture fails.
    edges = np.roll(corners, -1, axis=0) - corners
    delta = np.column_stack((-edges[:, 1], edges[:, 0]))
    delta *= 6 / np.linalg.norm(delta, axis=1)[:, None]
    samples = corners[:, None] + edges[:, None] * np.linspace(.04, .96, 24)[None, :, None]

    def bright(points):
        x, y = np.rint(points).astype(int).transpose(2, 0, 1)
        return mask[y.clip(0, mask.shape[0]-1), x.clip(0, mask.shape[1]-1)] > 0

    counts = (bright(samples + delta[:, None]) & ~bright(samples - delta[:, None])).sum(axis=1)
    if min(counts) < 7 or counts.sum() < 59:
        return 0
    interior = np.zeros_like(mask)
    cv.fillConvexPoly(interior, np.rint(corners).astype(np.int32), 255)
    if cv.mean(mask, mask=interior)[0] < 255 * .65:
        return 0
    return counts.sum()


def recover_outline(image, gray):
    """Estimate bounds for palm context only. Never infer ink beneath a hand."""
    # Reduce the influence of warm desk surfaces and fingers on the contour.
    blue, _, red = cv.split(image)
    neutral = cv.subtract(gray, cv.subtract(cv.subtract(red, blue), 12))
    _, mask = cv.threshold(neutral, min(180, max(133, gray.mean() + 17)), 255, cv.THRESH_BINARY)
    mask = cv.morphologyEx(mask, cv.MORPH_OPEN, np.ones((5, 5), np.uint8))
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    best, score = None, 0
    for contour in sorted(contours, key=cv.contourArea, reverse=True)[:3]:
        if cv.contourArea(contour) < mask.size * .065:
            break
        polygon = cv.approxPolyDP(contour, .009 * cv.arcLength(contour, True), True)[:, 0].astype(np.float32)
        lines = np.stack([polygon, np.roll(polygon, -1, axis=0)], axis=1)
        lengths = np.linalg.norm(lines[:, 1] - lines[:, 0], axis=1)
        indices = sorted(lengths.argsort()[-8:])
        indices = [i for i in indices if lengths[i] > min(gray.shape) * .115]
        if len(indices) < 4:
            continue
        for points in _intersections(lines[list(combinations(indices, 4))]):
            corners = ordered(points, gray.shape)
            if corners is None or not .08 < cv.contourArea(corners) / mask.size < .80:
                continue
            support = _support(mask, corners)
            if support > score:
                best, score = corners, support
    return best
