#version 330
// The picture for the projector or the displays, computed for each pixel in one pass:
//     pixel -> place on the ring, or on one of two flat displays -> direction seen by the animal -> what is there -> grey value
// The ring is what the spherical mirror throws onto the toroidal screen. Its mapping is that of the Panda3D program
// (VR_core.py, slice11.egg): 12 tiles of 30 degrees, each a flat view of 30 x 70 degrees, bottom of the view at the inner edge.
// Two flat displays meet in a V ahead of the animal and open towards it. The left half of the picture is the left one. What is behind them is
// drawn as through two windows, right for an eye at the entered place. Scenes 4 and 5 are on the glass itself, as VR_HAS draws them: they are
// evenly spaced there, and instead of a direction the place on the glass is worked out.
// The same is worked out the other way round for the replica of what the animal sees (view 1): direction -> place on the ring or display -> grey value.
// Axes of the scene: x right, y ahead, z up. The animal's eye is at (0, position, EYE).

uniform vec2 size;        // of the picture in pixels
uniform int view;         // 0 the picture for the projector, 1 what the animal sees: straight ahead in the middle, evenly spaced in degrees
uniform vec3 looks;       // view 1: how far to each side, lowest and highest direction, radians
uniform mat2 oriented;    // turned and mirrored about the middle of the ring or of each display: from the place seen there to that on the usual picture
uniform int shape;        // 0 the ring, 1 two flat displays
uniform vec4 display;     // width and height of one, height of the eye above its lower edge, half the gap where they meet; in cm
uniform vec2 vee;         // from the eye to the edge where they meet, in cm; half the angle between them in radians
uniform vec2 centre;      // of the ring, from the middle of the picture, in halves of its height, up is positive
uniform vec2 ring;        // inner and outer radius, in halves of the height
uniform float turn;       // of the ring on the picture, radians, counterclockwise
uniform int scene;        // 0 one grey, 1 tunnel, 2 grating all around, 3 grating in a round patch, 4 stripes on the glass, 5 grating on the glass
uniform float background; // where there is nothing: grey value 0..1
uniform float blank;      // the grey of scene 0 and of the wall between gratings
uniform float position;   // of the animal along the tunnel
uniform vec4 tunnel;      // half width, height, length of one period of the stripes (scene 4: in cm), 0
uniform vec4 grating;     // direction in radians, spatial frequency, phase in radians, contrast
uniform bool same_over_height; // scene 5: as many stripes over the height of a display as over its width
uniform vec3 patch_at;    // to the right and up in radians, radius

out vec4 colour;

const float PI = 3.14159265358979;
const float EYE = 4.0;
const float TILE = PI / 6.0;
const float HALF_WIDTH = tan(radians(15.0)), HALF_HEIGHT = tan(radians(35.0));
const float PATCH_DISTANCE = 3.0;
// The wall of the gratings: a cylinder around the animal, open behind it
const float RADIUS = 20.0, FOOT = -20.0, WALL_HEIGHT = 200.0, OPEN_ANGLE = PI / 2.0;

vec3 through_display(vec2 p) {
    float across = p.x * size.y / size.x;  // -1 at the left end of the picture, 0 where they meet, 1 at the right end
    float along = display.w + abs(across) * display.x;
    return vec3((p.x < 0.0 ? -1.0 : 1.0) * along * sin(vee.y), vee.x - along * cos(vee.y), 0.5 * (p.y + 1.0) * display.y - display.z);
}

// Place on the glass in widths of a display: from the middle between the two to the right, up from the middle; and from the inner edge outwards
vec3 on_glass(vec2 p) {
    float across = p.x * size.y / size.x;
    float upright = same_over_height ? 1.0 : display.y / display.x;
    return vec3(across + (p.x < 0.0 ? -1.0 : 1.0) * display.w / display.x, 0.5 * p.y * upright, abs(across));
}

vec3 direction(vec2 p) {
    if (scene >= 4)
        return on_glass(p);
    if (shape == 1)
        return through_display(p);
    float height = (length(p) - ring.x) / (ring.y - ring.x);
    float around = mod(atan(p.y, p.x) - turn + PI * 7.0 / 12.0, 2.0 * PI);
    float tile = floor(around / TILE);
    float across = sin(around - tile * TILE) / sin(TILE);  // as on the model of the ring, not quite even
    vec2 v = vec2((2.0 * across - 1.0) * HALF_WIDTH, 1.0);
    float a = tile * TILE;  // to the right
    return vec3(v.x * cos(a) + v.y * sin(a), v.y * cos(a) - v.x * sin(a), (2.0 * height - 1.0) * HALF_HEIGHT);
}

// Place on the plane of the patch, from its middle: to the right, up. z < 0: behind the animal
vec3 on_patch(vec3 d) {
    float h = patch_at.x, v = patch_at.y;
    vec3 ahead = vec3(cos(v) * sin(h), cos(v) * cos(h), sin(v));
    vec3 right = vec3(cos(h), -sin(h), 0.0);
    float away = dot(d, ahead);
    return vec3(dot(d, right), dot(d, cross(right, ahead)), 1.0) * PATCH_DISTANCE / (abs(away) < 1e-6 ? 1e-6 : away);
}

// Phase of the stripes in the direction d, wherever the walls end
float phase(vec3 d) {
    if (scene == 1)
        return 2.0 * PI * (position + d.y * tunnel.x / max(abs(d.x), 1e-6)) / tunnel.z;
    if (scene == 4)
        return 2.0 * PI * (d.z * display.x - position) / tunnel.z;
    if (scene == 5)
        return 2.0 * PI * grating.y * (cos(grating.x) * d.y + sin(grating.x) * d.x) + grating.z;
    if (scene == 3) {
        vec3 q = on_patch(d);
        return 2.0 * PI * grating.y * (cos(grating.x) * q.y + sin(grating.x) * q.x) + grating.z;
    }
    float along = 0.5 - atan(d.x, d.y) / (2.0 * PI - OPEN_ANGLE);  // 0 at the right end of the wall, 1 at the left
    float up = (EYE + d.z * RADIUS / length(d.xy) - FOOT) / WALL_HEIGHT;
    return grating.y * 2.0 * PI * (cos(grating.x) * along + 3.0 * sin(grating.x) * up) + grating.z;
}

float grey(vec3 d, float soften) {
    if (scene == 0)
        return blank;
    if (scene == 1) {
        float z = EYE + d.z * tunnel.x / max(abs(d.x), 1e-6);
        return z < 0.0 || z > tunnel.y ? 0.0 : 0.5 + 0.5 * soften * sin(phase(d));
    }
    if (scene == 4)
        return 0.5 + 0.5 * soften * sin(phase(d));
    if (scene == 5)
        return 0.5 + 0.5 * soften * grating.w * sin(phase(d));
    if (scene == 3) {
        vec3 q = on_patch(d);
        if (q.z < 0.0 || length(q.xy) > patch_at.z)
            return background;
    } else if (abs(atan(d.x, d.y)) > PI - OPEN_ANGLE / 2.0)
        return background;
    return 0.5 + 0.5 * soften * grating.w * sin(phase(d));
}

// Place on the usual picture, from the place p on the turned or mirrored one. The displays are turned one by one: left stays left
vec2 usual(vec2 p) {
    if (shape == 0)
        return oriented * p;
    float half_width = 0.5 * size.x / size.y, side = p.x < 0.0 ? -1.0 : 1.0;
    vec2 q = oriented * vec2(p.x / half_width - side, p.y);
    return vec2(side * half_width * max(1.0 + side * q.x, 1e-5), q.y);
}

// Where the animal sees the direction d on the usual picture; z is 0 where there is no screen. The inverse of direction()
vec3 seen_at(vec3 d) {
    if (shape == 1) {
        float side = d.x < 0.0 ? -1.0 : 1.0, towards = abs(d.x) * cos(vee.y) + d.y * sin(vee.y);
        if (towards < 1e-6)
            return vec3(0.0);
        float across = (vee.x * abs(d.x) / towards - display.w) / display.x;
        float up = 2.0 * (d.z * vee.x * sin(vee.y) / towards + display.z) / display.y - 1.0;
        return vec3(side * max(across, 1e-5) * size.x / size.y, up, across >= 0.0 && across <= 1.0 && abs(up) <= 1.0);
    }
    float a = atan(d.x, d.y), tile = floor(a / TILE + 0.5), b = a - tile * TILE;
    float across = clamp(0.5 + 0.5 * tan(b) / HALF_WIDTH, 0.0, 1.0), up = d.z / (length(d.xy) * cos(b)) / HALF_HEIGHT;
    float around = tile * TILE + asin(across * sin(TILE)) - PI * 7.0 / 12.0 + turn;
    float r = mix(ring.x, ring.y, 0.5 + 0.5 * up);
    return vec3(r * cos(around), r * sin(around), abs(up) <= 1.0);
}

// For a place in pixels: the place on the usual picture, and z is 0 where nothing is drawn
vec3 place(vec2 at) {
    vec2 p = at - 0.5 * size;
    if (view == 1) {
        float right = p.x / (0.5 * size.x) * looks.x, up = mix(looks.y, looks.z, 0.5 + p.y / size.y);
        return seen_at(vec3(cos(up) * sin(right), cos(up) * cos(right), sin(up)));
    }
    p = p / (0.5 * size.y) - centre;
    float r = length(p);
    return vec3(usual(p), shape == 1 || r >= ring.x && r <= ring.y);
}

void main() {
    vec2 p = gl_FragCoord.xy;
    // Stripes finer than a pixel fade to their mean instead of making new patterns
    float at = phase(direction(place(p).xy));
    float outwards = shape == 1 && p.x < 0.5 * size.x ? -1.0 : 1.0;  // not across the edge where the displays meet
    vec2 change = vec2(phase(direction(place(p + vec2(outwards, 0.0)).xy)) - at, phase(direction(place(p + vec2(0.0, 1.0)).xy)) - at);
    float x = min(length(change), 2.0 * PI) / 2.0;
    float soften = x < 1e-3 ? 1.0 : sin(x) / x;
    float sum = 0.0;
    for (int i = 0; i < 4; i++) {  // four places in the pixel, for smooth edges
        vec3 q = place(p + vec2[4](vec2(-0.125, -0.375), vec2(0.375, -0.125), vec2(0.125, 0.375), vec2(-0.375, 0.125))[i]);
        if (q.z > 0.5)
            sum += grey(direction(q.xy), soften);
    }
    colour = vec4(vec3(sum / 4.0), 1.0);
}
