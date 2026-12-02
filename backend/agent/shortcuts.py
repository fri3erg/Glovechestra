"""the only key presses the agent can make.

mapping.json names commands from this table and never contains keys, so an edited or tampered
mapping can't type arbitrary text or press dangerous combinations. each combo is a tuple of
pynput Key names, held down together in order and released in reverse.
"""

ALLOWLIST: dict[str, tuple[str, ...]] = {
    # windows and focus
    "next_window": ("alt", "tab"),
    "prev_window": ("alt", "shift", "tab"),
    "task_view": ("cmd", "tab"),
    "focus_next": ("tab",),
    "focus_prev": ("shift", "tab"),
    "enter": ("enter",),
    "escape": ("esc",),
    "space": ("space",),
    # navigation
    "up": ("up",),
    "down": ("down",),
    "left": ("left",),
    "right": ("right",),
    "page_up": ("page_up",),
    "page_down": ("page_down",),
    "back": ("alt", "left"),
    "forward": ("alt", "right"),
    # media
    "play_pause": ("media_play_pause",),
    "next_track": ("media_next",),
    "prev_track": ("media_previous",),
    "volume_up": ("media_volume_up",),
    "volume_down": ("media_volume_down",),
    "mute": ("media_volume_mute",),
    # presentations
    "start_slideshow": ("f5",),
}
