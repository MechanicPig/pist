"""Drive terminal controls after Textual has laid out the current screen."""

import asyncio

from textual.errors import NoWidget
from textual.widgets import Button
lazy from textual.pilot import Pilot


async def click_button(pilot: Pilot[None], target: str | Button) -> None:
    """Wait for layout before sending a real mouse click to an enabled button."""
    try:
        async with asyncio.timeout(5):
            await pilot.app.screen.wait_for_refresh()
            while True:
                screen = pilot.app.screen
                button = (
                    next(iter(screen.query(Button).filter(target)), None)
                    if isinstance(target, str)
                    else target
                )
                if (
                    button is not None
                    and button.is_mounted
                    and button.region
                    and not button.disabled
                ):
                    x, y, width, height = button.region
                    offset = (width // 2, height // 2)
                    try:
                        hit, _ = screen.get_widget_at(x + offset[0], y + offset[1])
                    except NoWidget:
                        pass
                    else:
                        if hit is button:
                            break
                await pilot.pause()
    except TimeoutError as error:
        raise AssertionError(f'{target} never became clickable on {pilot.app.screen!r}') from error
    assert await pilot.click(button, offset=offset), f'Click missed {target} on {screen!r}'
