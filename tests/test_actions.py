"""Tests for actions and macro step execution against FakeOutput."""

from __future__ import annotations

import asyncio
import unittest

from g13ctl import actions, keys as K
from g13ctl.output import FakeOutput


class DummyHost:
    def __init__(self):
        self.out = FakeOutput()
        self.switched: list[str] = []
        self.screens: list[str] = []

    def switch_profile(self, name: str, manual: bool = True) -> None:
        self.switched.append(name)

    def lcd_command(self, screen: str) -> None:
        self.screens.append(screen)


class TestActions(unittest.TestCase):
    def test_key_action_hold_and_refcount(self):
        async def run():
            host = DummyHost()
            a1 = actions.build({"type": "key", "keys": "ctrl+c"})
            a2 = actions.build({"type": "key", "keys": "ctrl+v"})
            await a1.press(host)
            await a2.press(host)
            # Releasing a1 must NOT release leftctrl because a2 still holds it
            await a1.release(host)
            self.assertIn(K.key_code("ctrl"), host.out.held)
            await a2.release(host)
            self.assertEqual(len(host.out.held), 0)

        asyncio.run(run())

    def test_text_and_macro_actions(self):
        async def run():
            host = DummyHost()
            act = actions.build({"type": "text", "text": "Hi!"})
            await act.press(host)
            self.assertEqual(len(host.out.held), 0)
            self.assertGreater(len(host.out.keys()), 4)

            host.out.events.clear()
            m = actions.build({
                "type": "macro",
                "steps": [["down", "shift"], ["tap", "a"], ["up", "shift"]],
                "repeat": "once",
            })
            await m.press(host)
            assert isinstance(m, actions.MacroAction) and m.task
            await m.task
            self.assertEqual(len(host.out.held), 0)
            self.assertEqual(
                host.out.keys(),
                [(42, 1), (30, 1), (30, 0), (42, 0)],
            )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
