"""The stimuli for a participant, computed by the graphics card for each pixel: pixel -> direction in which the eye sees it, in degrees -> luminance -> value for the screen.

This file is never run in Python. It is translated for the graphics card of the computer and for that of the headset, see ../vr/glsl.py for what can stand here.
Axes: x right, y ahead, z up. right and up are azimuth and elevation, so a size in degrees is the same everywhere on a flat screen, also far from its middle.
"""

from ..vr.glsl import atan, cos, floor, gl_FragCoord, length, mat3, max, min, mod, normalize, pow, sin, vec2, vec3, vec4

size: vec2          # of the picture in pixels
corner: vec2        # its lower left pixel, if several are drawn beside each other
view: int           # 0 a flat screen, 1 one eye in a headset
flat_screen: vec3   # width and height of the picture and the viewing distance, in cm
eye: vec3           # view 0: the place straight ahead of the eyes, from the middle of the picture, in cm. View 1: the eye, from the middle of the head, in m
tangents: vec4      # view 1: how far the eye sees to the left, right, down and up
turned: mat3        # view 1: the direction of the eye in the room or to the head
away: float         # view 1: the picture seems to be so far away, in m. 0: without end
grey: float         # luminance, 0 to 1
gamma: float
pattern: int        # 0 none, 1 grating, 2 checkerboard
shape: int          # 0 circle, 1 square, 2 everywhere
contrast: float
place: vec2         # of its middle, degrees
extent: vec2        # half of the hole and half of the size, degrees
stripes: vec3       # cycles per degree, direction in radians, side of a check in degrees
phase: float        # in cycles
over: float         # -1: black and white have changed places
fixation: vec4           # colour, and radius in degrees
sensor: vec3        # field for a light sensor: in which corner (-1 or 1, twice), and its side in cm. 0: none
sensor_on: float

PI: float = 3.14159265358979
DEGREES: float = 57.2957795130823


def direction(p: vec2) -> vec2:
    """Azimuth and elevation in degrees. p: 0 to 1 over the picture"""
    d: vec3 = vec3((p.x - 0.5) * flat_screen.x - eye.x, flat_screen.z, (p.y - 0.5) * flat_screen.y - eye.y)
    if view == 1:
        e: vec3 = turned * vec3(tangents.x + p.x * (tangents.y - tangents.x), tangents.z + p.y * (tangents.w - tangents.z), -1.0)
        d = vec3(e.x, -e.z, e.y)
        if away > 0.0:
            d = normalize(d) * away + vec3(eye.x, -eye.z, eye.y)
    return vec2(atan(d.x, d.y), atan(d.z, length(d.xy))) * DEGREES


def light(p: vec2) -> vec3:
    if view == 0 and sensor.z > 0.0:
        aside: vec2 = vec2(0.5 - sensor.x * (p.x - 0.5), 0.5 - sensor.y * (p.y - 0.5)) * flat_screen.xy
        if aside.x <= sensor.z and aside.y <= sensor.z:
            return vec3(sensor_on)
    at: vec2 = direction(p)
    if length(at) < fixation.w:
        return fixation.xyz
    q: vec2 = at - place
    off: float = length(q) if shape == 0 else max(max(q.x, -q.x), max(q.y, -q.y))
    if pattern == 0 or shape != 2 and (off > extent.y or off < extent.x):
        return vec3(grey)
    value: float = sin(2.0 * PI * (stripes.x * (cos(stripes.y) * q.x + sin(stripes.y) * q.y) - phase))
    if pattern == 2:
        value = 1.0 if mod(floor(q.x / stripes.z) + floor(q.y / stripes.z), 2.0) < 1.0 else -1.0
    return vec3(grey * (1.0 + contrast * over * value))


def main() -> vec4:
    total: vec3 = vec3(0.0)
    for i in range(4):  # four places in the pixel, for smooth edges. Their mean is taken before gamma, as the eye does
        at: vec2 = gl_FragCoord.xy - corner + (vec2(-0.125, -0.375), vec2(0.375, -0.125), vec2(0.125, 0.375), vec2(-0.375, 0.125))[i]
        total += light(at / size)
    return vec4(pow(min(max(total / 4.0, vec3(0.0)), vec3(1.0)), vec3(1.0 / gamma)), 1.0)
