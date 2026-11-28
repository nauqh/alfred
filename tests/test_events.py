"""The Lavalink event handlers: the now playing view's triggers."""

from __future__ import annotations

import lavalink
import pytest

from alfred.events import LavalinkEventHandler
from alfred.music.player import AlfredPlayer
from tests.conftest import make_track


class FakeNowPlaying:
    """Records which views it was asked to show and hide."""

    def __init__(self) -> None:
        self.shown: list[AlfredPlayer] = []
        self.hidden: list[int] = []

    async def show(self, player: AlfredPlayer) -> None:
        self.shown.append(player)

    async def hide(self, guild_id: int) -> None:
        self.hidden.append(guild_id)


class FakePresence:
    """Records which tracks the presence was told about (or told to go quiet)."""

    def __init__(self) -> None:
        self.started: list[lavalink.AudioTrack] = []
        self.quieted: int = 0

    async def track_started(self, track: lavalink.AudioTrack) -> None:
        self.started.append(track)

    async def quiet(self) -> None:
        self.quieted += 1


@pytest.fixture
def now_playing() -> FakeNowPlaying:
    return FakeNowPlaying()


@pytest.fixture
def presence() -> FakePresence:
    return FakePresence()


@pytest.fixture
def handler(now_playing: FakeNowPlaying, presence: FakePresence) -> LavalinkEventHandler:
    return LavalinkEventHandler(now_playing, presence)  # type: ignore[arg-type]


async def _raise_exception(
    handler: LavalinkEventHandler, player: AlfredPlayer, track: lavalink.AudioTrack | None
) -> None:
    event = lavalink.TrackExceptionEvent(
        player=player,
        track=track,
        message="boom",
        severity=lavalink.Severity.SUSPICIOUS,
        cause="boom",
        cause_stacktrace="",
    )
    await handler.on_track_exception(event)


@pytest.mark.asyncio
async def test_a_failing_track_is_not_replayed(
    handler: LavalinkEventHandler, player: AlfredPlayer
) -> None:
    current = make_track("current")
    upcoming = make_track("upcoming")
    player.current = current
    player.queue.append(upcoming)

    await _raise_exception(handler, player, current)

    # A failing track must not be re-queued: the player advances to `upcoming` on its own.
    assert player.queue == [upcoming]


@pytest.mark.asyncio
async def test_a_failure_without_a_track_is_still_logged(
    handler: LavalinkEventHandler, player: AlfredPlayer, caplog: pytest.LogCaptureFixture
) -> None:
    # The player can already have moved past the track by the time the exception arrives.
    await _raise_exception(handler, player, None)

    assert "boom" in caplog.text


@pytest.mark.asyncio
async def test_a_stuck_track_is_not_advanced_here(
    handler: LavalinkEventHandler, player: AlfredPlayer
) -> None:
    current = make_track("current")
    upcoming = make_track("upcoming")
    player.current = current
    player.queue.append(upcoming)

    await handler.on_track_stuck(lavalink.TrackStuckEvent(player=player, track=current, threshold=100))

    # Advancing is lavalink's own handler's job; this hook must not touch the queue.
    assert player.queue == [upcoming]


@pytest.mark.asyncio
async def test_a_track_starting_shows_its_view(
    handler: LavalinkEventHandler,
    now_playing: FakeNowPlaying,
    presence: FakePresence,
    player: AlfredPlayer,
) -> None:
    track = make_track("current")
    player.current = track

    await handler.on_track_start(lavalink.TrackStartEvent(player=player, track=track))

    assert now_playing.shown == [player]
    assert presence.started == [track]


@pytest.mark.asyncio
async def test_the_queue_ending_takes_the_view_down(
    handler: LavalinkEventHandler,
    now_playing: FakeNowPlaying,
    presence: FakePresence,
    player: AlfredPlayer,
) -> None:
    await handler.on_queue_end(lavalink.QueueEndEvent(player=player))

    assert now_playing.hidden == [player.guild_id]
    assert presence.quieted == 1