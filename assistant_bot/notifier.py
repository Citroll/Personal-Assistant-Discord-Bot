"""
Sends alerts: a channel post plus, depending on the flags, a DM. Shared by
every feature so they all notify people the same way.
"""
import discord


class Notifier:
    def __init__(self, client: discord.Client, owner_id: int, channel_id: int):
        self.client = client
        self.owner_id = owner_id
        self.channel_id = channel_id

    async def send(
        self,
        message: str,
        ping_everyone: bool = False,
        dm: bool = True,
        dm_user_id: int | None = None,
    ) -> None:
        """Sends a channel message and, depending on the flags, a DM.
        - dm_user_id set: DMs that specific person AND @-mentions them in the
          channel message (e.g. a game with a known owner).
        - dm=True (default) with no dm_user_id: DMs the bot owner (e.g.
          calendar reminders).
        - ping_everyone: pings @everyone in the channel message instead (e.g.
          a game with no known owner).
        Delivery failures are logged, never raised.
        """
        if dm_user_id is not None:
            await self._dm(dm_user_id, message)
        elif dm:
            await self._dm(self.owner_id, message)

        channel = self.client.get_channel(self.channel_id)
        if not channel:
            print(f"Could not find channel with ID {self.channel_id}")
            return

        if dm_user_id is not None:
            channel_message = f"<@{dm_user_id}> {message}"
            mentions = discord.AllowedMentions(users=True, everyone=False)
        elif ping_everyone:
            channel_message = f"@everyone {message}"
            mentions = discord.AllowedMentions(everyone=True)
        else:
            channel_message = message
            mentions = discord.AllowedMentions.none()

        try:
            await channel.send(channel_message, allowed_mentions=mentions)
        except discord.HTTPException as e:
            print(f"Failed to post to channel: {e}")

    async def _dm(self, user_id: int, message: str) -> None:
        try:
            user = await self.client.fetch_user(user_id)
            await user.send(message)
        except discord.HTTPException as e:
            print(f"Failed to DM user {user_id}: {e}")
