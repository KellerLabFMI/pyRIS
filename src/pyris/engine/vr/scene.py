"""The picture for the projector or the displays, computed by the graphics card for each pixel in one pass:
    pixel -> place on the ring, or on one of two flat displays -> direction seen by the animal -> what is there -> grey value

This file is never run in Python. It is translated once for the graphics card, see glsl.py for what can stand here.

The ring is what the spherical mirror throws onto the toroidal screen. Its mapping is that of the Panda3D program
(VR_core.py, slice11.egg): 12 tiles of 30 degrees, each a flat view of 30 x 70 degrees, bottom of the view at the inner edge.
Two flat displays meet in a V ahead of the animal and open towards it. The left half of the picture is the left one. What is behind them is
drawn as through two windows, right for an eye at the entered place. Scenes 4 and 5 are on the glass itself, as VR_HAS draws them: they are
evenly spaced there, and instead of a direction the place on the glass is worked out.
The same is worked out the other way round for the replica of what the animal sees (view 1): direction -> place on the ring or display -> grey value.
Axes of the scene: x right, y ahead, z up. The animal's eye is at (0, position, EYE).
"""

from .glsl import (asin, atan, clamp, cos, cross, dot, floor, gl_FragCoord, length, mat2, mix, mod, radians, sin, tan, vec2, vec3, vec4)

size: vec2         # of the picture in pixels
view: int          # 0 the picture for the projector, 1 what the animal sees: straight ahead in the middle, evenly spaced in degrees
looks: vec3        # view 1: how far to each side, lowest and highest direction, radians
oriented: mat2     # turned and mirrored about the middle of the ring or of each display: from the place seen there to that on the usual picture
shape: int         # 0 the ring, 1 two flat displays
display: vec4      # width and height of one, height of the eye above its lower edge, half the gap where they meet; in cm
vee: vec2          # from the eye to the edge where they meet, in cm; half the angle between them in radians
centre: vec2       # of the ring, from the middle of the picture, in halves of its height, up is positive
ring: vec2         # inner and outer radius, in halves of the height
turn: float        # of the ring on the picture, radians, counterclockwise
scene: int         # 0 one grey, 1 tunnel, 2 grating all around, 3 grating in a round patch, 4 stripes on the glass, 5 grating on the glass
background: float  # where there is nothing: grey value 0..1
blank: float       # the grey of scene 0 and of the wall between gratings
position: float    # of the animal along the tunnel
tunnel: vec4       # half width, height, length of one period of the stripes (scene 4: in cm), 0
grating: vec4      # direction in radians, spatial frequency, phase in radians, contrast
same_over_height: bool  # scene 5: as many stripes over the height of a display as over its width
patch_at: vec3     # to the right and up in radians, radius

PI: float = 3.14159265358979
EYE: float = 4.0
TILE: float = PI / 6.0
HALF_WIDTH: float = tan(radians(15.0))
HALF_HEIGHT: float = tan(radians(35.0))
PATCH_DISTANCE: float = 3.0
# The wall of the gratings: a cylinder around the animal, open behind it
RADIUS: float = 20.0
FOOT: float = -20.0
WALL_HEIGHT: float = 200.0
OPEN_ANGLE: float = PI / 2.0


def through_display(p: vec2) -> vec3:
    across: float = p.x * size.y / size.x  # -1 at the left end of the picture, 0 where they meet, 1 at the right end
    along: float = display.w + abs(across) * display.x
    return vec3((-1.0 if p.x < 0.0 else 1.0) * along * sin(vee.y), vee.x - along * cos(vee.y), 0.5 * (p.y + 1.0) * display.y - display.z)


def on_glass(p: vec2) -> vec3:
    """Place on the glass in widths of a display: from the middle between the two to the right, up from the middle; and from the inner edge outwards"""
    across: float = p.x * size.y / size.x
    upright: float = 1.0 if same_over_height else display.y / display.x
    return vec3(across + (-1.0 if p.x < 0.0 else 1.0) * display.w / display.x, 0.5 * p.y * upright, abs(across))


def direction(p: vec2) -> vec3:
    if scene >= 4:
        return on_glass(p)
    if shape == 1:
        return through_display(p)
    height: float = (length(p) - ring.x) / (ring.y - ring.x)
    around: float = mod(atan(p.y, p.x) - turn + PI * 7.0 / 12.0, 2.0 * PI)
    tile: float = floor(around / TILE)
    across: float = sin(around - tile * TILE) / sin(TILE)  # as on the model of the ring, not quite even
    v: vec2 = vec2((2.0 * across - 1.0) * HALF_WIDTH, 1.0)
    a: float = tile * TILE  # to the right
    return vec3(v.x * cos(a) + v.y * sin(a), v.y * cos(a) - v.x * sin(a), (2.0 * height - 1.0) * HALF_HEIGHT)


def on_patch(d: vec3) -> vec3:
    """Place on the plane of the patch, from its middle: to the right, up. z < 0: behind the animal"""
    h: float = patch_at.x
    v: float = patch_at.y
    ahead: vec3 = vec3(cos(v) * sin(h), cos(v) * cos(h), sin(v))
    right: vec3 = vec3(cos(h), -sin(h), 0.0)
    away: float = dot(d, ahead)
    return vec3(dot(d, right), dot(d, cross(right, ahead)), 1.0) * PATCH_DISTANCE / (1e-6 if abs(away) < 1e-6 else away)


def phase(d: vec3) -> float:
    """Phase of the stripes in the direction d, wherever the walls end"""
    if scene == 1:
        return 2.0 * PI * (position + d.y * tunnel.x / max(abs(d.x), 1e-6)) / tunnel.z
    if scene == 4:
        return 2.0 * PI * (d.z * display.x - position) / tunnel.z
    if scene == 5:
        return 2.0 * PI * grating.y * (cos(grating.x) * d.y + sin(grating.x) * d.x) + grating.z
    if scene == 3:
        q: vec3 = on_patch(d)
        return 2.0 * PI * grating.y * (cos(grating.x) * q.y + sin(grating.x) * q.x) + grating.z
    along: float = 0.5 - atan(d.x, d.y) / (2.0 * PI - OPEN_ANGLE)  # 0 at the right end of the wall, 1 at the left
    up: float = (EYE + d.z * RADIUS / length(d.xy) - FOOT) / WALL_HEIGHT
    return grating.y * 2.0 * PI * (cos(grating.x) * along + 3.0 * sin(grating.x) * up) + grating.z


def grey(d: vec3, soften: float) -> float:
    if scene == 0:
        return blank
    if scene == 1:
        z: float = EYE + d.z * tunnel.x / max(abs(d.x), 1e-6)
        return 0.0 if z < 0.0 or z > tunnel.y else 0.5 + 0.5 * soften * sin(phase(d))
    if scene == 4:
        return 0.5 + 0.5 * soften * sin(phase(d))
    if scene == 5:
        return 0.5 + 0.5 * soften * grating.w * sin(phase(d))
    if scene == 3:
        q: vec3 = on_patch(d)
        if q.z < 0.0 or length(q.xy) > patch_at.z:
            return background
    elif abs(atan(d.x, d.y)) > PI - OPEN_ANGLE / 2.0:
        return background
    return 0.5 + 0.5 * soften * grating.w * sin(phase(d))


def usual(p: vec2) -> vec2:
    """Place on the usual picture, from the place p on the turned or mirrored one. The displays are turned one by one: left stays left"""
    if shape == 0:
        return oriented * p
    half_width: float = 0.5 * size.x / size.y
    side: float = -1.0 if p.x < 0.0 else 1.0
    q: vec2 = oriented * vec2(p.x / half_width - side, p.y)
    return vec2(side * half_width * max(1.0 + side * q.x, 1e-5), q.y)


def seen_at(d: vec3) -> vec3:
    """Where the animal sees the direction d on the usual picture; z is 0 where there is no screen. The inverse of direction()"""
    if shape == 1:
        side: float = -1.0 if d.x < 0.0 else 1.0
        towards: float = abs(d.x) * cos(vee.y) + d.y * sin(vee.y)
        if towards < 1e-6:
            return vec3(0.0)
        beside: float = (vee.x * abs(d.x) / towards - display.w) / display.x
        above: float = 2.0 * (d.z * vee.x * sin(vee.y) / towards + display.z) / display.y - 1.0
        return vec3(side * max(beside, 1e-5) * size.x / size.y, above, 0.0 <= beside <= 1.0 and abs(above) <= 1.0)
    a: float = atan(d.x, d.y)
    tile: float = floor(a / TILE + 0.5)
    b: float = a - tile * TILE
    across: float = clamp(0.5 + 0.5 * tan(b) / HALF_WIDTH, 0.0, 1.0)
    up: float = d.z / (length(d.xy) * cos(b)) / HALF_HEIGHT
    around: float = tile * TILE + asin(across * sin(TILE)) - PI * 7.0 / 12.0 + turn
    r: float = mix(ring.x, ring.y, 0.5 + 0.5 * up)
    return vec3(r * cos(around), r * sin(around), abs(up) <= 1.0)


def place(at: vec2) -> vec3:
    """For a place in pixels: the place on the usual picture, and z is 0 where nothing is drawn"""
    p: vec2 = at - 0.5 * size
    if view == 1:
        right: float = p.x / (0.5 * size.x) * looks.x
        up: float = mix(looks.y, looks.z, 0.5 + p.y / size.y)
        return seen_at(vec3(cos(up) * sin(right), cos(up) * cos(right), sin(up)))
    p = p / (0.5 * size.y) - centre
    r: float = length(p)
    return vec3(usual(p), shape == 1 or ring.x <= r <= ring.y)


def main() -> vec4:
    p: vec2 = gl_FragCoord.xy
    # Stripes finer than a pixel fade to their mean instead of making new patterns
    at: float = phase(direction(place(p).xy))
    outwards: float = -1.0 if shape == 1 and p.x < 0.5 * size.x else 1.0  # not across the edge where the displays meet
    change: vec2 = vec2(phase(direction(place(p + vec2(outwards, 0.0)).xy)) - at, phase(direction(place(p + vec2(0.0, 1.0)).xy)) - at)
    x: float = min(length(change), 2.0 * PI) / 2.0
    soften: float = 1.0 if x < 1e-3 else sin(x) / x
    total: float = 0.0
    for i in range(4):  # four places in the pixel, for smooth edges
        q: vec3 = place(p + (vec2(-0.125, -0.375), vec2(0.375, -0.125), vec2(0.125, 0.375), vec2(-0.375, 0.125))[i])
        if q.z > 0.5:
            total += grey(direction(q.xy), soften)
    return vec4(vec3(total / 4.0), 1.0)
