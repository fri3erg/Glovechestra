"""turns an allow-listed command into real key presses with pynput, or only prints it (dry run)."""

from pynput.keyboard import Controller, Key

from backend.agent.shortcuts import ALLOWLIST


def resolve(command: str) -> list[Key]:
    return [getattr(Key, name) for name in ALLOWLIST[command]]


class PynputKeyboard:
    def __init__(self):
        self.controller = Controller()

    def press(self, command: str) -> None:
        keys = resolve(command)
        pressed = []
        try:
            for key in keys:  # hold modifiers first, e.g. alt then tab
                self.controller.press(key)
                pressed.append(key)
        finally:
            for key in reversed(pressed):  # always release, or alt could stay stuck down
                self.controller.release(key)


class DryRunKeyboard:
    """for testing with the fake glove: random gestures must not alt-tab your desktop."""

    def press(self, command: str) -> None:
        resolve(command)  # still fail on a command that has no keys
        print(f"   [dry run] would press {'+'.join(ALLOWLIST[command])}")
