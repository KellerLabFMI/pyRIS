"""The sections of the Settings page of a setup with the VR controller (settings_page.py)."""

from __future__ import annotations

from ...drivers import choices, named
from ..settings_page import LIVE, RESTART, _Field as F


def _encoder(cfg: dict) -> list[F]:
    """Only for the encoder at a counter of a board; the other sensors have none of these."""
    if named(cfg, "ball").driver != "quadrature_encoder":
        return []
    return [
        F(("ball", "encoder", "counter"), "Counter", tip="Of an NI board, for example Dev1/ctr0"),
        F(("ball", "encoder", "a_terminal"), "Input of A (empty: the usual one)", tip="For example /Dev1/PFI8"),
        F(("ball", "encoder", "b_terminal"), "Input of B (empty: the usual one)", tip="For example /Dev1/PFI10"),
        F(("ball", "encoder", "decoding"), "Edges counted", "choice", [
            ("X4", "X4: all of A and B"), ("X2", "X2: both of A"), ("X1", "X1: one of A"), ("two_pulses", "Two pulses: A forward, B backward")],
          tip="X4 is the finest. The others count less while a wheel trembles at rest"),
        F(("ball", "encoder", "reversed"), "Count the other way", "bool", tip="If running forward counts as backward"),
        F(("ball", "encoder", "filter_us"), "Ignore pulses shorter than", "float", lo=0, hi=10000, decimals=2, suffix=" µs",
          tip="Against noise on the cable. 0: no filter. Keep it below half a pulse at the highest speed")]


def sections(cfg: dict) -> list[tuple]:
    return [
        ("General", ("hardware", "vr_controller_file"), RESTART, [
            F(("hardware", "ball"), "Running sensor (ball or wheel)", "choice", choices("ball")),
            F(("hardware", "analog_out"), "Board", "choice", choices("analog_out")),
            F(("vr_controller_file",), "File with the present settings",
              tip="Read by the auxiliary recorder, which writes them into the .ach file of each recording")]),
        ("Sensor", ("ball",), RESTART, [
            F(("ball", "resource"), "VISA name", tip="USB::...::RAW, as NI MAX shows it"),
            F(("ball", "forward_byte"), "Byte of the report: forward", "int", lo=0, hi=63),
            F(("ball", "rotation_byte"), "Byte of the report: rotation", "int", lo=0, hi=63),
            F(("ball", "input"), "Encoder: analog input", tip="Only for a rotary encoder, for example Dev3/ai0"),
            F(("ball", "dead_band_v"), "Encoder: at rest up to", "float", lo=0, hi=10, decimals=3, suffix=" V",
              tip="The encoder's voltage at rest is not exactly 0"),
            *_encoder(cfg)]),
        ("Board", ("outputs",), RESTART, [
            F(("outputs", "running"), "Running (empty: not wired)"),
            F(("outputs", "visual_flow"), "Visual flow (empty: not wired)"),
            F(("outputs", "rotation"), "Rotation (empty: not wired)"),
            F(("outputs", "perturbation"), "Perturbation (empty: not wired)"),
            F(("outputs", "running_playback"), "Running of the played recording (empty: not wired)"),
            F(("outputs", "playback_trigger"), "Trigger input that starts a playback"),
            F(("outputs", "gate"), "Gate input for perturbations (empty: none)"),
            F(("outputs", "start"), "Input that starts perturbations (empty: none)", tip="Its rising edge starts one. It has to be high for 50 ms or longer"),
            F(("outputs", "gain"), "Factor of the visual flow (empty: not wired)", tip="1 V for the usual gain, 0 V without feedback"),
            F(("outputs", "light_playback"), "Light of the played recording (empty: not wired)",
              tip="Gives the recorded voltage of the light again. Only for a light that this voltage may drive")]),
        ("Playback", ("playback",), LIVE, [
            F(("playback", "channels", "shutter"), "Channel of the shutter",
              tip="Names as in the .ach file of the recording. A playback starts where this channel goes up."),
            F(("playback", "channels", "visual_flow"), "Channel of the visual flow"),
            F(("playback", "channels", "running_playback"), "Channel of running"),
            F(("playback", "channels", "perturbation"), "Channel of the perturbations"),
            F(("playback", "channels", "light_playback"), "Channel of the light", tip="Read only if the output for it is entered (Board)")]),
        ("Display", ("display",), LIVE, [
            F(("display", "seconds"), "Time shown", "float", lo=1, hi=60, decimals=0, suffix=" s")]),
    ]
