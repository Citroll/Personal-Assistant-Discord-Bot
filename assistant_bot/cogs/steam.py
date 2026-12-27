"""
Steam sale tracking: watchlist slash commands, plus sale alerts. Games with a
known owner ping that person; games with no owner ping @everyone.

Service calls that hit the network or take the watchlist lock run via
asyncio.to_thread so they never block the Discord event loop.
"""
import asyncio

import discord
from discord import app_commands

from assistant_bot.cogs.base import FeatureCog
from assistant_bot.services import steam as steam_service


class SteamCheckError(Exception):
    """Some games' prices couldn't be fetched this check."""

    def __init__(self, failed: list[str]):
        shown = ", ".join(failed[:5]) + (f" and {len(failed) - 5} more" if len(failed) > 5 else "")
        super().__init__(f"Couldn't fetch prices for {len(failed)} game(s): {shown}. Will retry next check.")
        self.failed = failed


class SteamCog(FeatureCog):
    feature_name = "Steam"

    wishlist = app_commands.Group(name="wishlist", description="Manage Steam wishlist imports")

    async def run_check(self) -> None:
        result = await asyncio.to_thread(steam_service.check_for_new_sales, self.bot.store)
        for game in result.newly_on_sale:
            message = (
                f"🎮 **Sale alert:** {game['name']} is now "
                f"{game['discount_percent']}% off — "
                f"${game['final_price']:.2f} (was ${game['initial_price']:.2f})"
            )
            added_by = game.get("added_by")
            if added_by:
                await self.bot.notifier.send(message, dm_user_id=int(added_by))
            else:
                await self.bot.notifier.send(message, ping_everyone=True, dm=False)

        if result.failed:
            # Raised after alerts go out, so the bot records it for /status
            # without losing the sales that were found.
            raise SteamCheckError(result.failed)

    @app_commands.command(name="addgame", description="Track a Steam game's price by store link or App ID")
    @app_commands.describe(link_or_id="Steam store URL (e.g. store.steampowered.com/app/1091500/...) or a raw App ID")
    async def addgame(self, interaction: discord.Interaction, link_or_id: str):
        appid = steam_service.extract_appid(link_or_id)
        if appid is None:
            await interaction.response.send_message(
                "Couldn't find an App ID in that. Paste the full store page link, or just the numeric ID.",
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        info = await asyncio.to_thread(steam_service.get_price_info, appid)
        name = info["name"] if info else f"App {appid}"
        added = await asyncio.to_thread(steam_service.add_game, appid, name, added_by=interaction.user.id)

        if added:
            await interaction.followup.send(
                f"✅ Added **{name}** (App ID `{appid}`) to the watchlist. "
                f"{interaction.user.mention} will be pinged personally when it goes on sale."
            )
        else:
            await interaction.followup.send(f"**{name}** is already on the watchlist.")

    @app_commands.command(name="removegame", description="Stop tracking a Steam game")
    @app_commands.describe(link_or_id="Steam store URL or App ID")
    async def removegame(self, interaction: discord.Interaction, link_or_id: str):
        appid = steam_service.extract_appid(link_or_id)
        if appid is None:
            await interaction.response.send_message("Couldn't find an App ID in that.", ephemeral=True)
            return

        removed_name = await asyncio.to_thread(steam_service.remove_game, appid)
        if removed_name:
            await interaction.response.send_message(f"🗑️ Removed **{removed_name}** from the watchlist.")
        else:
            await interaction.response.send_message("That game wasn't on the watchlist.", ephemeral=True)

    @app_commands.command(name="listgames", description="Show the current Steam watchlist")
    async def listgames(self, interaction: discord.Interaction):
        games = await asyncio.to_thread(steam_service.load_watchlist)
        if not games:
            await interaction.response.send_message("Watchlist is empty.", ephemeral=True)
            return

        lines = []
        for g in games:
            added_by = g.get("added_by")
            owner_tag = f" — <@{added_by}>" if added_by else ""
            lines.append(f"• {g['name']} (`{g['appid']}`){owner_tag}")

        await interaction.response.send_message(
            "**Steam watchlist:**\n" + "\n".join(lines),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @wishlist.command(name="import", description="Import your public Steam wishlist into the watchlist")
    @app_commands.describe(
        profile="Your Steam profile URL (steamcommunity.com/profiles/<id> or /id/<vanity>) or raw SteamID64"
    )
    async def wishlist_import(self, interaction: discord.Interaction, profile: str):
        await interaction.response.defer()
        added, skipped, error = await asyncio.to_thread(
            steam_service.import_wishlist, profile, added_by=interaction.user.id
        )

        if error:
            await interaction.followup.send(f"⚠️ {error}")
            return

        lines = [f"✅ Imported **{len(added)}** game(s) from {interaction.user.mention}'s wishlist."]
        if skipped:
            lines.append(f"({len(skipped)} were already on the watchlist and left untouched.)")
        lines.append(f"{interaction.user.mention} will be personally pinged when any of these go on sale.")

        await interaction.followup.send(
            "\n".join(lines),
            allowed_mentions=discord.AllowedMentions.none(),
        )
