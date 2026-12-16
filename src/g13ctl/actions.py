"""Runtime actions built from binding dicts."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Protocol

from . import keys as K
from .output import Output

log = logging.getLogger(__name__)

TAP_DELAY = 0.008  # seconds between synthetic key transitions


class Host(Protocol):
    """What actions may ask the daemon to do."""

    out: Output

    def switch_profile(self, name: str, manual: bool = True) -> None: ...
    def lcd_command(self, screen: str) -> None: ...


class Action:
    def __init__(self, spec: dict):
        self.spec = spec

    async def press(self, host: Host) -> None:  # pragma: no cover - interface
        pass

    async def release(self, host: Host) -> None:
        pass

    def describe(self) -> str:
        return describe(self.spec)


class NoneAction(Action):
    pass


class KeyAction(Action):
    """Mirror the G-key: combo held while the G-key is held."""

    def __init__(self, spec: dict):
        super().__init__(spec)
        self.codes = K.parse_combo(spec["keys"])

    async def press(self, host: Host) -> None:
        for i, c in enumerate(self.codes):
            if i:
                await asyncio.sleep(0)  # yield; keeps modifier ordering sane
            host.out.press(c)

    async def release(self, host: Host) -> None:
        for c in reversed(self.codes):
            host.out.release(c)


async def type_text(out: Output, text: str) -> None:
    shift = K.OUT_NAME_TO_CODE["leftshift"]
    for ch in text:
        m = K.char_to_key(ch)
        if m is None:
            continue
        code, need_shift = m
        if need_shift:
            out.press(shift)
        out.press(code)
        await asyncio.sleep(TAP_DELAY)
        out.release(code)
        if need_shift:
            out.release(shift)
        await asyncio.sleep(TAP_DELAY)


class TextAction(Action):
    async def press(self, host: Host) -> None:
        await type_text(host.out, self.spec["text"])


class CmdAction(Action):
    async def press(self, host: Host) -> None:
        cmd = self.spec["cmd"]
        log.info("run: %s", cmd)
        try:
            await asyncio.create_subprocess_shell(
                cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
                cwd=os.path.expanduser("~"),
            )
        except OSError as e:
            log.error("command failed: %s: %s", cmd, e)


async def run_steps(out: Output, steps: list) -> None:
    """Execute macro steps. Keys still held when the macro ends or is cancelled
    are released, so a cancelled macro can never leave a key stuck down."""
    held: list[int] = []
    try:
        for op, arg in steps:
            if op == "sleep":
                await asyncio.sleep(float(arg) / 1000.0)
            elif op == "text":
                await type_text(out, arg)
            else:
                codes = K.parse_combo(str(arg))
                if op in ("down", "tap"):
                    for c in codes:
                        out.press(c)
                        held.append(c)
                if op == "tap":
                    await asyncio.sleep(TAP_DELAY)
                if op in ("up", "tap"):
                    for c in reversed(codes):
                        if c in held:
                            held.remove(c)
                            out.release(c)
                await asyncio.sleep(TAP_DELAY)
    finally:
        for c in reversed(held):
            out.release(c)


class MacroAction(Action):
    def __init__(self, spec: dict):
        super().__init__(spec)
        self.steps = spec["steps"]
        self.repeat = spec.get("repeat", "once")
        self.task: asyncio.Task | None = None

    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    async def _loop(self, host: Host) -> None:
        while True:
            await run_steps(host.out, self.steps)
            await asyncio.sleep(0.001)

    async def press(self, host: Host) -> None:
        if self.repeat == "once":
            if not self.running():
                self.task = asyncio.create_task(run_steps(host.out, self.steps))
        elif self.repeat == "while_held":
            if not self.running():
                self.task = asyncio.create_task(self._loop(host))
        elif self.repeat == "toggle":
            if self.running():
                self.stop()
            else:
                self.task = asyncio.create_task(self._loop(host))

    async def release(self, host: Host) -> None:
        if self.repeat == "while_held":
            self.stop()

    def stop(self) -> None:
        if self.running():
            self.task.cancel()


class ProfileAction(Action):
    async def press(self, host: Host) -> None:
        host.switch_profile(self.spec["name"], manual=True)


class LcdAction(Action):
    async def press(self, host: Host) -> None:
        host.lcd_command(self.spec["screen"])


_TYPES = {
    "none": NoneAction,
    "key": KeyAction,
    "text": TextAction,
    "cmd": CmdAction,
    "macro": MacroAction,
    "profile": ProfileAction,
    "lcd": LcdAction,
}


def build(spec: dict) -> Action:
    return _TYPES[spec.get("type", "none")](spec)


def describe(spec: dict | None) -> str:
    """Short human label for LCD / GUI."""
    if not spec:
        return ""
    t = spec.get("type")
    if t == "key":
        return spec["keys"]
    if t == "text":
        return f'"{spec["text"]}"'
    if t == "cmd":
        return f"$ {spec['cmd']}"
    if t == "macro":
        return f"macro ({len(spec.get('steps', []))} steps)"
    if t == "profile":
        return f"profile: {spec['name']}"
    if t == "lcd":
        return f"lcd: {spec['screen']}"
    return ""
