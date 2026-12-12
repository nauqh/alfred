"""Alfred's Lavalink player - a `lavalink.DefaultPlayer` that knows where its tracks came from."""

from __future__ import annotations

import asyncio
import dataclasses
import logging

import lavalink

logger = logging.getLogger(__name__)

PLAYLIST_KEY = "alfred.playlist"
RESUMED_KEY = "alfred.resumed"

# A failure before this much playback is a track that never really started; the node has
# already tried every client on it, so replaying would only fail again.
RESUME_FLOOR_MS = 10_000


@dataclasses.dataclass(frozen=True, slots=True)
class PlaylistRef:
    """Where a queued track came from, so ``/queue`` can credit the playlist it belongs to."""

    name: str
    url: str | None = None


def set_playlist(track: lavalink.AudioTrack, playlist: PlaylistRef) -> None:
    """Tag a track with the playlist it was loaded from."""
    track.extra[PLAYLIST_KEY] = playlist


def get_playlist(track: lavalink.AudioTrack) -> PlaylistRef | None:
    """Return the playlist a track was loaded from, if it was loaded from one."""
    playlist = track.extra.get(PLAYLIST_KEY)
    return playlist if isinstance(playlist, PlaylistRef) else None


class AlfredPlayer(lavalink.DefaultPlayer):
    """
    Adds to the default player a history-aware `stop` that resets rather than merely stopping,
    and one resume for a track whose stream dies partway through.
    """

    def __init__(self, guild_id: int, node: lavalink.Node) -> None:
        super().__init__(guild_id, node)

        # The text channel the now playing view is posted in - the channel of the last command
        # that queued a track.
        self.text_channel_id: int | None = None

        # The track that just failed mid-playback, and where to pick it up again.
        self._resume: tuple[lavalink.AudioTrack, int] | None = None

    async def handle_event(self, event: lavalink.Event) -> None:
        """
        Resume a track that failed partway through, once, instead of advancing past it.

        YouTube stream URLs expire mid-track, and the plugin's re-fetch of the stream can be
        refused (`Invalid status code for player api response: 400`). A fresh play goes back
        through every client and usually works. The node sends `TrackExceptionEvent` and then a
        ``loadFailed`` `TrackEndEvent`, which the default handler would answer by advancing.
        """
        if isinstance(event, lavalink.TrackExceptionEvent):
            track = event.track
            position = self.position
            if (
                track is not None
                and track.is_seekable
                and not track.extra.get(RESUMED_KEY)
                and RESUME_FLOOR_MS <= position < track.duration
            ):
                self._resume = (track, position)
            return

        if isinstance(event, lavalink.TrackEndEvent) and self._resume is not None:
            track, position = self._resume
            self._resume = None
            if event.track is track:
                track.extra[RESUMED_KEY] = True
                logger.info("Resuming %r at %sms on guild %s", track.title, position, self.guild_id)
                try:
                    # `play_track`, not `play`: `play` would also re-queue the track for looping.
                    await self.play_track(track, start_time=position)
                    self._last_position = position
                    return
                except lavalink.RequestError as e:
                    logger.warning("Failed to resume %r on guild %s: %s", track.title, self.guild_id, e)

        await super().handle_event(event)

    async def stop(self) -> None:
        """
        Stop playback and reset the player: queue, loop and shuffle.

        Local state is reset even when the node cannot be reached - this also runs when the bot
        has been disconnected from voice, which is exactly when the node may already be gone.
        """
        try:
            await super().stop()
        except (lavalink.LavalinkError, OSError, asyncio.TimeoutError) as e:
            logger.warning("Failed to stop player on guild %s cleanly: %s", self.guild_id, e)
            self.current = None

        self.queue.clear()
        self.loop = self.LOOP_NONE
        self.shuffle = False

        # `DefaultPlayer.play` dispatches this too when it runs out of queue, so handling must
        # stay idempotent.
        self.client._dispatch_event(lavalink.QueueEndEvent(self))
