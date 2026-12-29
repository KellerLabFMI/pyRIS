"""The picture for the projector or the displays, computed by the graphics card for each pixel in one pass:
    pixel -> place on the ring, or on one of two flat displays -> direction seen by the animal -> what is there -> grey value

This file is never run in Python. It is translated once for the graphics card, see glsl.py for what can stand here.

The ring is what the spherical mirror throws onto the toroidal screen. Its mapping is that of the Panda3D program
(VR_core.py, slice11.egg): 12 tiles of 30 degrees, each a flat view of 30 x 70 degrees, bottom of the view at the inner edge.
Two flat displays meet in a V ahead of the animal and open towards it. The left half of the picture is the left one. What is behind them is
drawn as through two windows, right for an eye at the entered place. Scenes 4 and 5 are on the glass itself, as VR_HAS draws them: they are
evenly spaced there, and instead of a direction the place on the glass is worked out.
Scenes 6 and 7 are the 2D tunnel and the LFM tunnel: straight walls with the pictures of the old programs on them (patterns.npz). Scene 8 are
patches with gratings on such walls. Scene 9 is sparse noise on the wall of the gratings; its picture is made by noise.py.
The same is worked out the other way round for the replica of what the animal sees (view 1): direction -> place on the ring or display -> grey value.
Axes of the scene: x right, y ahead, z up. The animal's eye is at (0, position, EYE).
For a person (engine/person/world.py) the same scenes are seen on one flat screen at a viewing distance (shape 2), or by each eye in a headset (shape 3): only the way
from the pixel to the direction, and to the place on the glass, is another one. pose.x, position and the height in `tunnel` are then those of this eye, `turned` has the
direction of the head, and grey values are luminances, so the gamma of the screen is taken out at the end.
"""

from .glsl import (asin, atan, clamp, cos, cross, dot, floor, fract, gl_FragCoord, length, log2, mat2, mat3, mix, mod, normalize, pow, radians, sampler2D,
                   sampler2DArray, sin, sqrt, tan, textureLod, textureSize, vec2, vec3, vec4)

size: vec2         # of the picture in pixels
view: int          # 0 the picture for the projector, 1 what the animal sees: straight ahead in the middle, evenly spaced in degrees
looks: vec3        # view 1: how far to each side, lowest and highest direction, radians
oriented: mat2     # turned and mirrored about the middle of the ring or of each display: from the place seen there to that on the usual picture
shape: int         # 0 the ring, 1 two flat displays, 2 a flat screen in front of a person, 3 one eye in a headset
display: vec4      # width and height of one, height of the eye above its lower edge, half the gap where they meet; in cm. Shape 3: of a screen that hangs there, for scenes 4 and 5
vee: vec2          # from the eye to the edge where they meet, in cm; half the angle between them in radians
centre: vec2       # of the ring, from the middle of the picture, in halves of its height, up is positive
ring: vec2         # inner and outer radius, in halves of the height
turn: float        # of the ring on the picture, radians, counterclockwise
scene: int         # 0 one grey, 1 tunnel, 2 grating all around, 3 grating in a round patch, 4 stripes on the glass, 5 grating on the glass, 6 2D tunnel, 7 LFM tunnel,
                   # 8 grating patches on the walls, 9 sparse noise, 10 calibration image
background: float  # where there is nothing: grey value 0..1
blank: float       # the grey of scene 0 and of the wall between gratings
position: float    # of the animal along the tunnel
tunnel: vec4       # half width, height, length of one period of the stripes (scene 4: in cm) or of one picture on the wall, height of the eye (6, 7, 8)
pose: vec2         # scene 6, and all scenes for a person: to the right of the middle. Scene 6: turned to the left in radians
course: vec4       # scene 6, along the tunnel: its beginning, where dots become stripes, its end, the target. Scene 8: where the walls are grey: from and to ahead of the animal, from and to above the floor
patch_wall: vec4   # scene 7: the patch is on the wall -1 left, 1 right, 2 on both (scene 8), 0 there is none; its lower and upper edge above the floor; 0
patch_along: vec3  # scenes 7 and 8: from and to, ahead of the animal; how much farther back the wall is from which it has its pattern (scene 7)
dots: sampler2D
stripes: sampler2D
target_dashes: sampler2D
noise: sampler2D   # scene 9: across is up the wall, up is around it
calibration: sampler2D  # scene 10: all directions, 360 degrees across and 50 below to 50 above the eye
blocks: sampler2DArray  # one piece of the walls of scene 7 in each layer
grating: vec4      # direction in radians, spatial frequency, phase in radians, contrast. Scene 8: stripes over the height of a patch, along it, phase, contrast
same_over_height: bool  # scene 5: as many stripes over the height of a display as over its width
patch_at: vec3     # to the right and up in radians, radius
# For a person:
corner: vec2       # lower left pixel, if several pictures are drawn beside each other
flat_screen: vec3  # shape 2: width and height of the picture and the viewing distance, in cm
eye: vec3          # shape 2: the place straight ahead of the eyes, from the middle of the picture, in cm. Shape 3: the eye from the middle of the head: right, ahead, up, in m
tangents: vec4     # shape 3: how far the eye sees to the left, right, down and up
turned: mat3       # from the axes of the eye to those of the scene
away: float        # shape 3: what has a direction but no place seems to be so far away, in m. 0: without end
gamma: float       # luminance = value ^ gamma
fixation: vec4     # colour, and radius in degrees, straight ahead
sensor: vec3       # shape 2, field for a light sensor: in which corner (-1 or 1, twice), and its side in cm. 0: none
sensor_on: float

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
# Around the patches on the walls: a black one, 18 away, from 12 below the eye. It hides what is farther away. The wall of the sparse noise ends 40 above its foot
BLACK_RADIUS: float = 18.0
BLACK_FOOT: float = -12.0
NOISE_HEIGHT: float = 40.0
CALIBRATED_UP: float = PI / 3.6  # so far up and down goes the calibration image: 50 degrees
TARGET_LOW: float = 1.6  # the target of the 2D tunnel is a blue cylinder that hangs from the ceiling and ends here
TAPS: int = 8  # places in a picture for one pixel, see mean_of


def through_display(p: vec2) -> vec3:
    across: float = p.x * size.y / size.x  # -1 at the left end of the picture, 0 where they meet, 1 at the right end
    along: float = display.w + abs(across) * display.x
    return vec3((-1.0 if p.x < 0.0 else 1.0) * along * sin(vee.y), vee.x - along * cos(vee.y), 0.5 * (p.y + 1.0) * display.y - display.z)


def on_glass(p: vec2) -> vec3:
    """Place on the glass in widths of a display: from the middle between the two to the right, up from the middle; and from the inner edge outwards"""
    across: float = p.x * size.y / size.x
    upright: float = 1.0 if same_over_height else display.y / display.x
    return vec3(across + (-1.0 if p.x < 0.0 else 1.0) * display.w / display.x, 0.5 * p.y * upright, abs(across))


def of_eye(p: vec2) -> vec3:
    """Direction in the axes of a person's eye, 1 ahead. p: 0 to 1 over the picture"""
    if shape == 2:
        return vec3((p.x - 0.5) * flat_screen.x - eye.x, flat_screen.z, (p.y - 0.5) * flat_screen.y - eye.y) / flat_screen.z
    return vec3(mix(tangents.x, tangents.y, p.x), 1.0, mix(tangents.z, tangents.w, p.y))


def for_person(p: vec2) -> vec3:
    d: vec3 = turned * of_eye(p)
    if scene == 4 or scene == 5:
        upright: float = 1.0 if same_over_height else display.y / display.x
        q: vec2 = p - 0.5
        if shape == 3:  # on a screen that hangs in the room
            q = (eye.xz + (away - eye.y) / max(d.y, 1e-6) * d.xz) * 100.0 / display.xy
            if d.y < 1e-6 or abs(q.x) > 0.5 or abs(q.y) > 0.5:
                return vec3(0.0, 9.0, 0.0)
        return vec3(q.x, q.y * upright, abs(q.x))
    if away > 0.0 and (scene == 2 or scene == 3 or scene == 9):
        return normalize(d) * away + eye
    return d


def direction(p: vec2) -> vec3:
    if shape > 1:
        return for_person(p)
    if scene == 4 or scene == 5:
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


def on_wall(d: vec3, side: float) -> vec2:
    """Place on the wall on one side: along the tunnel from the animal, up from the floor"""
    t: float = (side * tunnel.x - (pose.x if scene == 6 or shape > 1 else 0.0)) / (side * max(side * d.x, 1e-6))
    return vec2(t * d.y, tunnel.w + t * d.z)


def phase(d: vec3) -> float:
    """Phase of the stripes in the direction d, wherever the walls end"""
    if scene == 1:
        return 2.0 * PI * (position + on_wall(d, -1.0 if d.x < 0.0 else 1.0).x) / tunnel.z
    if scene == 4:
        return 2.0 * PI * (d.z * display.x - position) / tunnel.z
    if scene == 5:
        return 2.0 * PI * grating.y * (cos(grating.x) * d.y + sin(grating.x) * d.x) + grating.z
    if scene == 8:
        w: vec2 = on_wall(d, -1.0 if d.x < 0.0 else 1.0)
        return 2.0 * PI * (grating.y * (w.x - (patch_along.x if d.x < 0.0 else patch_along.y)) / (patch_along.y - patch_along.x) + grating.x * (w.y - patch_wall.y) / (patch_wall.z - patch_wall.y)) + grating.z
    if scene == 3:
        q: vec3 = on_patch(d)
        return 2.0 * PI * grating.y * (cos(grating.x) * q.y + sin(grating.x) * q.x) + grating.z
    along: float = 0.5 - atan(d.x, d.y) / (2.0 * PI - OPEN_ANGLE)  # 0 at the right end of the wall, 1 at the left
    up: float = (EYE + d.z * RADIUS / length(d.xy) - FOOT) / WALL_HEIGHT
    return grating.y * 2.0 * PI * (cos(grating.x) * along + 3.0 * sin(grating.x) * up) + grating.z


def on_walls(d: vec3, soften: float) -> float:
    """Grating patches on the walls beside the animal"""
    side: float = -1.0 if d.x < 0.0 else 1.0
    w: vec2 = on_wall(d, side)
    if course.x < w.x < course.y and course.z < w.y < course.w and length(vec2(tunnel.x, w.x)) < BLACK_RADIUS:
        there: bool = (patch_wall.x == side or patch_wall.x == 2.0) and patch_along.x < w.x < patch_along.y and patch_wall.y < w.y < patch_wall.z
        return 0.5 + 0.5 * soften * grating.w * sin(phase(d)) if there else blank
    return background if abs(atan(d.x, d.y)) > PI - OPEN_ANGLE / 2.0 or d.z * BLACK_RADIUS < BLACK_FOOT * length(d.xy) else 0.0


def sparse_noise(d: vec3) -> float:
    along: float = 0.5 - atan(d.x, d.y) / (2.0 * PI - OPEN_ANGLE)
    up: float = (EYE + d.z * RADIUS / length(d.xy) - FOOT) / NOISE_HEIGHT
    if min(along, up) < 0.0 or max(along, up) > 1.0:
        return background
    return textureLod(noise, vec2(up, along), 0.0).x


def grey(d: vec3, soften: float) -> float:
    if scene == 0:
        return blank
    if scene == 8:
        return on_walls(d, soften)
    if (scene == 4 or scene == 5) and d.y > 8.0:  # beside the screen in the headset
        return background
    if scene == 9:
        return sparse_noise(d)
    if scene == 1:
        z: float = on_wall(d, -1.0 if d.x < 0.0 else 1.0).y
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


def heading(d: vec3) -> vec3:
    c: float = cos(pose.y)
    s: float = sin(pose.y)
    return vec3(d.x * c - d.y * s, d.x * s + d.y * c, d.z)


def level(pixels: vec2, gx: vec2, gy: vec2) -> float:
    a: float = length(gx * pixels)
    b: float = length(gy * pixels)
    return log2(max(max(min(a, b), max(a, b) / float(TAPS)), 1.0))


def mean_of(picture: sampler2D, at: vec2, gx: vec2, gy: vec2) -> float:
    """Mean over a pixel that covers gx and gy of a picture. Walls are seen from the side, so one of the two is much longer: TAPS places along it.
    The graphics card's own filter (textureGrad) would do the same, but on some cards draws lines where two pieces of a wall meet"""
    pixels: vec2 = vec2(textureSize(picture, 0))
    along: vec2 = gx if length(gx * pixels) > length(gy * pixels) else gy
    fine: float = level(pixels, gx, gy)
    total: float = 0.0
    for i in range(TAPS):
        total += textureLod(picture, at + ((float(i) + 0.5) / float(TAPS) - 0.5) * along, fine).x
    return total / float(TAPS)


def mean_of_blocks(at: vec2, gx: vec2, gy: vec2) -> float:
    """The same for the walls of the LFM tunnel, at.x in pieces"""
    pixels: vec3 = vec3(textureSize(blocks, 0))
    along: vec2 = gx if length(gx * pixels.xy) > length(gy * pixels.xy) else gy
    fine: float = level(pixels.xy, gx, gy)
    total: float = 0.0
    for i in range(TAPS):
        q: vec2 = at + ((float(i) + 0.5) / float(TAPS) - 0.5) * along
        total += textureLod(blocks, vec3(fract(q.x), q.y, mod(floor(q.x), pixels.z)), fine).x
    return total / float(TAPS)


def dashes(at: vec2, dx: vec2, dy: vec2) -> vec3:
    return mix(vec3(51.0, 51.0, 51.0), vec3(0.0, 176.0, 240.0), mean_of(target_dashes, at, dx, dy)) / 255.0


def tunnel_2d(d: vec3, dx: vec3, dy: vec3) -> vec3:
    """The 2D tunnel, black floor and ceiling, open at both ends. dx, dy: the directions of the neighbouring pixels, to blur what is finer than a pixel"""
    radii: vec2 = vec2(0.4125 * tunnel.x, 1.485)  # of the target
    side: float = -1.0 if d.x < 0.0 else 1.0
    wall: float = (side * tunnel.x - pose.x) / (side * max(abs(d.x), 1e-6))
    flat_ones: float = (tunnel.y - tunnel.w if d.z > 0.0 else tunnel.w) / max(abs(d.z), 1e-6)
    end: float = (course.z - position if d.y > 0.0 else position - course.x) / max(abs(d.y), 1e-6)
    e: vec2 = vec2(pose.x, position - course.w) / radii
    f: vec2 = d.xy / radii
    a: float = dot(f, f)
    b: float = dot(e, f)
    under: float = b * b - a * (dot(e, e) - 1.0)
    if under > 0.0:
        t: float = (-b - sqrt(under)) / a
        z: float = tunnel.w + t * d.z
        if t > 0.0 and TARGET_LOW < z < tunnel.y:
            p: vec2 = e + t * f
            grain: float = max(length(dx - d), length(dy - d)) * t / 2.0
            return dashes(vec2(-0.0625 - atan(p.y, p.x) / (2.0 * PI), (z - TARGET_LOW) / 8.8), vec2(grain / 10.0, 0.0), vec2(0.0, grain / 8.8))
        bottom: float = (TARGET_LOW - tunnel.w) / max(d.z, 1e-6)
        below: vec2 = e + bottom * f
        if d.z > 0.0 and dot(below, below) < 1.0:
            return dashes(below * vec2(0.16, 0.1875), (dx.xy - d.xy) * bottom / 8.0, (dy.xy - d.xy) * bottom / 8.0)
    if end < min(wall, flat_ones):
        return vec3(background)
    if flat_ones < wall:
        return vec3(0.0)
    at: vec2 = on_wall(d, side)
    part: vec2 = vec2(1.0 / tunnel.z, 1.0 / tunnel.y)
    gx: vec2 = (on_wall(dx, side) - at) * part / 2.0
    gy: vec2 = (on_wall(dy, side) - at) * part / 2.0
    along: float = position + at.x
    at = vec2(along - course.x, at.y) * part
    if along < course.y:
        return vec3(mix(42.0, 204.0, mean_of(dots, at, gx, gy)) / 255.0)
    return vec3(mean_of(stripes, vec2(side, 1.0) * at, gx, gy))  # a mirror image on the left


def on_calibration(d: vec3) -> vec2:
    return vec2(0.5 + atan(d.x, d.y) / (2.0 * PI), 0.5 + 0.5 * atan(d.z, length(d.xy)) / CALIBRATED_UP)


def calibration_image(d: vec3, dx: vec3, dy: vec3) -> vec3:
    """Lines and words for the directions, and the two edges of the ring"""
    if shape == 0 and abs(d.z) > 0.975 * HALF_HEIGHT:
        return vec3(1.0)
    at: vec2 = on_calibration(d)
    gx: vec2 = (on_calibration(dx) - at) / 2.0
    gy: vec2 = (on_calibration(dy) - at) / 2.0
    gx.x -= 0.5 * floor(2.0 * gx.x + 0.5)  # straight behind the animal its two ends meet
    gy.x -= 0.5 * floor(2.0 * gy.x + 0.5)
    return vec3(mean_of(calibration, at, gx, gy))


def lfm(d: vec3, dx: vec3, dy: vec3) -> vec3:
    """The LFM tunnel: only walls, the right one with black and white exchanged, and nothing behind the animal"""
    side: float = -1.0 if d.x < 0.0 else 1.0
    at: vec2 = on_wall(d, side)
    part: vec2 = vec2(1.0 / tunnel.z, 1.0 / tunnel.y)
    if at.y < 0.0 or at.y > tunnel.y or d.y < -abs(d.x) and shape < 2:  # a person can turn round
        return vec3(0.0)
    gx: vec2 = (on_wall(dx, side) - at) * part / 2.0
    gy: vec2 = (on_wall(dy, side) - at) * part / 2.0
    along: float = position + at.x
    if side == patch_wall.x and patch_wall.y < at.y < patch_wall.z and patch_along.x < at.x < patch_along.y:
        along -= patch_along.z
    white: float = mean_of_blocks(vec2(along / tunnel.z + 0.125, at.y * part.y), gx, gy)  # the first piece begins 2 units behind the animal
    return vec3(white if side < 0.0 else 1.0 - white)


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
    if shape > 1:
        return vec3((at - corner) / size, 1.0)
    p = p / (0.5 * size.y) - centre
    r: float = length(p)
    return vec3(usual(p), shape == 1 or ring.x <= r <= ring.y)


def over_all(p: vec2) -> vec4:
    """What a person sees in front of the scene: the dot to look at, and the field for a light sensor. The fourth value is 0 where there is nothing"""
    aside: vec2 = vec2(0.5 - sensor.x * (p.x - 0.5), 0.5 - sensor.y * (p.y - 0.5)) * flat_screen.xy
    if shape == 2 and sensor.z > 0.0 and aside.x <= sensor.z and aside.y <= sensor.z:
        return vec4(vec3(sensor_on), 1.0)
    d: vec3 = of_eye(p)
    return vec4(fixation.xyz, 1.0 if atan(length(d.xz), d.y) < radians(fixation.w) else 0.0)


def main() -> vec4:
    p: vec2 = gl_FragCoord.xy
    # Stripes finer than a pixel fade to their mean instead of making new patterns
    outwards: float = -1.0 if shape == 1 and p.x < 0.5 * size.x else 1.0  # not across the edge where the displays meet
    here: vec3 = direction(place(p).xy)
    beside: vec3 = direction(place(p + vec2(outwards, 0.0)).xy)
    above: vec3 = direction(place(p + vec2(0.0, 1.0)).xy)
    x: float = min(length(vec2(phase(beside) - phase(here), phase(above) - phase(here))), 2.0 * PI) / 2.0
    soften: float = 1.0 if x < 1e-3 else sin(x) / x
    total: vec3 = vec3(0.0)
    places: float = 2.0 if shape == 3 else 4.0  # in the pixel, for smooth edges. A headset has many pixels and a small graphics card
    for i in range(4):
        if float(i) >= places:
            break
        q: vec3 = place(p + (vec2(-0.125, -0.375), vec2(0.375, -0.125), vec2(0.125, 0.375), vec2(-0.375, 0.125))[i])
        if q.z < 0.5:
            continue
        if shape > 1:
            front: vec4 = over_all(q.xy)
            if front.w > 0.0:
                total += front.xyz
                continue
        d: vec3 = direction(q.xy)
        if scene == 6:
            total += tunnel_2d(heading(d), heading(d + beside - here), heading(d + above - here))
        elif scene == 7:
            total += lfm(d, d + beside - here, d + above - here)
        elif scene == 10:
            total += calibration_image(d, d + beside - here, d + above - here)
        else:
            total += vec3(grey(d, soften))
    total = total / places
    return vec4(pow(clamp(total, vec3(0.0), vec3(1.0)), vec3(1.0 / gamma)) if shape > 1 else total, 1.0)
