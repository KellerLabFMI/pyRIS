#version 330
// The picture for the projector, computed for each pixel in one pass:
//     pixel -> place on the ring -> direction seen by the animal -> what is there -> grey value
// The ring is what the spherical mirror throws onto the toroidal screen. Its mapping is that of the Panda3D program
// (VR_core.py, slice11.egg): 12 tiles of 30 degrees, each a flat view of 30 x 70 degrees, bottom of the view at the inner edge.
// Axes of the scene: x right, y ahead, z up. The animal's eye is at (0, position, EYE).

uniform vec2 size;        // of the picture in pixels
uniform vec2 centre;      // of the ring, from the middle of the picture, in halves of its height, up is positive
uniform vec2 ring;        // inner and outer radius, in halves of the height
uniform float turn;       // of the ring on the picture, radians, counterclockwise
uniform int scene;        // 0 one grey, 1 tunnel, 2 grating all around, 3 grating in a round patch
uniform float background; // where there is nothing: grey value 0..1
uniform float blank;      // the grey of scene 0 and of the wall between gratings
uniform float position;   // of the animal along the tunnel
uniform vec4 tunnel;      // half width, height, length of one period of the stripes, 0
uniform vec4 grating;     // direction in radians, spatial frequency, phase in radians, contrast
uniform vec3 patch_at;    // to the right and up in radians, radius

out vec4 colour;

const float PI = 3.14159265358979;
const float EYE = 4.0;
const float TILE = PI / 6.0;
const float HALF_WIDTH = tan(radians(15.0)), HALF_HEIGHT = tan(radians(35.0));
const float PATCH_DISTANCE = 3.0;
// The wall of the gratings: a cylinder around the animal, open behind it
const float RADIUS = 20.0, FOOT = -20.0, WALL_HEIGHT = 200.0, OPEN_ANGLE = PI / 2.0;

vec3 direction(vec2 p) {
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
    if (scene == 3) {
        vec3 q = on_patch(d);
        if (q.z < 0.0 || length(q.xy) > patch_at.z)
            return background;
    } else if (abs(atan(d.x, d.y)) > PI - OPEN_ANGLE / 2.0)
        return background;
    return 0.5 + 0.5 * soften * grating.w * sin(phase(d));
}

void main() {
    vec2 p = (gl_FragCoord.xy - 0.5 * size) / (0.5 * size.y) - centre;
    float pixel = 2.0 / size.y;
    // Stripes finer than a pixel fade to their mean instead of making new patterns
    float at = phase(direction(p));
    vec2 change = vec2(phase(direction(p + vec2(pixel, 0.0))) - at, phase(direction(p + vec2(0.0, pixel))) - at);
    float x = min(length(change), 2.0 * PI) / 2.0;
    float soften = x < 1e-3 ? 1.0 : sin(x) / x;
    float sum = 0.0;
    for (int i = 0; i < 4; i++) {  // four places in the pixel, for smooth edges
        vec2 q = p + pixel * (vec2[4](vec2(-0.125, -0.375), vec2(0.375, -0.125), vec2(0.125, 0.375), vec2(-0.375, 0.125))[i]);
        float r = length(q);
        if (r >= ring.x && r <= ring.y)
            sum += grey(direction(q), soften);
    }
    colour = vec4(vec3(sum / 4.0), 1.0);
}
