"""Tests for thumbstick deadzone, hysteresis, WASD and mouse modes."""

from __future__ import annotations

import unittest

from g13ctl import keys as K
from g13ctl.config import StickConfig
from g13ctl.output import FakeOutput
from g13ctl.stick import Stick, apply_deadzone, normalise


class TestStick(unittest.TestCase):
    def test_normalise_and_deadzone(self):
        self.assertAlmostEqual(normalise(127, 0, 255), 0.0, delta=0.02)
        self.assertAlmostEqual(normalise(0, 0, 255), -1.0, delta=0.01)
        self.assertAlmostEqual(normalise(255, 0, 255), 1.0, delta=0.01)
        self.assertEqual(apply_deadzone(0.1, -0.1, 0.25), (0.0, 0.0))
        vx, vy = apply_deadzone(1.0, 0.0, 0.2)
        self.assertAlmostEqual(vx, 1.0)
        self.assertAlmostEqual(vy, 0.0)

    def test_wasd_hysteresis(self):
        out = FakeOutput()
        st = Stick(out, StickConfig(mode="wasd", deadzone=20))
        w = K.key_code("w")
        # Push stick up (raw Y=0 -> -1.0)
        st.on_abs(1, 0)
        self.assertIn(w, out.held)
        # Relax to -0.42 (between RELEASE_AT=0.35 and PRESS_AT=0.50): still held!
        st.on_abs(1, int(127.5 * (1 - 0.42)))
        self.assertIn(w, out.held)
        # Return to center: released
        st.on_abs(1, 128)
        self.assertNotIn(w, out.held)

    def test_mouse_tick(self):
        out = FakeOutput()
        st = Stick(out, StickConfig(mode="mouse", deadzone=20, speed=1.0))
        self.assertFalse(st.tick())
        st.on_abs(0, 255)  # full right
        self.assertTrue(st.tick())
        rels = [e for e in out.events if e[0] == "rel"]
        self.assertEqual(len(rels), 1)
        self.assertGreater(rels[0][1], 0)


if __name__ == "__main__":
    unittest.main()
