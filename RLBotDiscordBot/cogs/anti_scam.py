"""
Anti-scam without the Message Content privileged intent.

Discord denied the Message Content intent for this app. The bot cannot read
content, embeds, or attachments from normal messages.

Instead, members can use the "Report Scam" message context menu command.
Discord always includes the target message in that interaction. The bot checks
the report against the old scam criteria and, when it matches, deletes the
author's recent messages. Moderators get an alert and must confirm the kick.
"""

import datetime
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional

import nextcord
from nextcord.ext import commands

from bot import RLBotDiscordBot
from config import GUILDS
from settings import SETTINGS_KEY_LOG_CHANNEL, SETTINGS_KEY_ANTI_SCAM_ENABLED

OFFENDING_EMBED_COUNT = 2
OFFENDING_CHANNEL_COUNT = 3
OFFENDING_TIME_WINDOW = datetime.timedelta(seconds=30)
MODERATOR_ROLE_NAME = "Moderator"

MESSAGE_CACHE_TTL = datetime.timedelta(minutes=5)
MAX_CACHED_MESSAGES = 5000
REPORT_COOLDOWN = datetime.timedelta(seconds=60)


@dataclass(frozen=True)
class RecentMessage:
    user_id: int
    channel_id: int
    message_id: int
    created_at: datetime.datetime
    is_moderator: bool = False


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _is_moderator_roles(roles) -> bool:
    return any(role.name == MODERATOR_ROLE_NAME for role in roles)


class KickConfirmView(nextcord.ui.View):
    def __init__(self, cog: "AntiScamCommands", author_id: int, author_name: str):
        super().__init__(timeout=None)
        self.cog = cog
        self.author_id = author_id
        self.author_name = author_name

    @nextcord.ui.button(label="Kick user", style=nextcord.ButtonStyle.danger)
    async def kick_button(self, button: nextcord.ui.Button, interaction: nextcord.Interaction):
        await self.cog.confirm_kick(interaction, self.author_id, self.author_name)

    @nextcord.ui.button(label="Dismiss", style=nextcord.ButtonStyle.secondary)
    async def dismiss_button(self, button: nextcord.ui.Button, interaction: nextcord.Interaction):
        await self.cog.dismiss_report(interaction)


class AntiScamCommands(commands.Cog):
    def __init__(self, bot: RLBotDiscordBot):
        self.bot = bot
        self.recent_messages: Deque[RecentMessage] = deque(maxlen=MAX_CACHED_MESSAGES)
        self.last_report_at: Dict[int, datetime.datetime] = {}
        self.last_action_at: Dict[int, datetime.datetime] = {}

    @commands.Cog.listener()
    async def on_message(self, message: nextcord.Message):
        if message.author.bot or message.guild is None:
            return

        created_at = message.created_at
        self._prune_cache(created_at)
        roles = getattr(message.author, "roles", ())
        self.recent_messages.append(
            RecentMessage(
                user_id=message.author.id,
                channel_id=message.channel.id,
                message_id=message.id,
                created_at=created_at,
                is_moderator=_is_moderator_roles(roles),
            )
        )

    def _prune_cache(self, now: datetime.datetime) -> None:
        cutoff = now - MESSAGE_CACHE_TTL
        while self.recent_messages and self.recent_messages[0].created_at < cutoff:
            self.recent_messages.popleft()

    @staticmethod
    def _reported_media_count(interaction: nextcord.Interaction, target_message: nextcord.Message) -> int:
        # nextcord can return the cached message for context menu commands.
        # Without the message content intent, the cached message has empty
        # embeds and attachments. The raw interaction payload has the full
        # target message, so prefer it when it is available.
        data = getattr(interaction, "data", None) or {}
        target_id = data.get("target_id")
        resolved_messages = (data.get("resolved") or {}).get("messages") or {}
        payload = resolved_messages.get(str(target_id)) if target_id is not None else None
        if isinstance(payload, dict) and ("embeds" in payload or "attachments" in payload):
            return len(payload.get("embeds") or []) + len(payload.get("attachments") or [])

        return len(getattr(target_message, "embeds", ())) + len(getattr(target_message, "attachments", ()))

    def _messages_in_window(self, target_message: nextcord.Message) -> List[RecentMessage]:
        target_time = target_message.created_at
        start = target_time - OFFENDING_TIME_WINDOW
        end = target_time + OFFENDING_TIME_WINDOW
        user_id = target_message.author.id

        messages: Dict[int, RecentMessage] = {}
        for cached in self.recent_messages:
            if cached.user_id != user_id:
                continue
            if start <= cached.created_at <= end:
                messages[cached.message_id] = cached

        cached_target = messages.get(target_message.id)
        if cached_target is not None:
            is_moderator = cached_target.is_moderator
        else:
            is_moderator = _is_moderator_roles(getattr(target_message.author, "roles", ()))

        messages[target_message.id] = RecentMessage(
            user_id=user_id,
            channel_id=target_message.channel.id,
            message_id=target_message.id,
            created_at=target_time,
            is_moderator=is_moderator,
        )
        return list(messages.values())

    def _find_scam_messages(self, target_message: nextcord.Message, media_count: int) -> List[RecentMessage]:
        if media_count < OFFENDING_EMBED_COUNT:
            return []

        messages = self._messages_in_window(target_message)
        channels = {message.channel_id for message in messages}
        if len(channels) < OFFENDING_CHANNEL_COUNT:
            return []
        return messages

    async def _is_moderator(self, guild: Optional[nextcord.Guild], author) -> bool:
        roles = getattr(author, "roles", None)
        if roles is not None:
            return _is_moderator_roles(roles)

        if any(cached.user_id == author.id and cached.is_moderator for cached in self.recent_messages):
            return True

        member = await self._get_member(guild, author.id)
        if member is None:
            return False
        return _is_moderator_roles(member.roles)

    async def _get_member(self, guild: Optional[nextcord.Guild], user_id: int):
        if guild is None:
            return None
        member = guild.get_member(user_id)
        if member is not None:
            return member
        try:
            return await guild.fetch_member(user_id)
        except Exception:
            return None

    async def _delete_messages(
        self, guild: nextcord.Guild, messages: List[RecentMessage], target_message: nextcord.Message
    ) -> int:
        deleted = 0
        for recent in messages:
            try:
                if recent.message_id == target_message.id:
                    await target_message.delete()
                else:
                    channel = guild.get_channel(recent.channel_id)
                    if channel is None:
                        channel = await guild.fetch_channel(recent.channel_id)
                    message = await channel.fetch_message(recent.message_id)
                    await message.delete()
                deleted += 1
            except Exception:
                self.bot.logger.debug("Could not delete scam message %s", recent.message_id, exc_info=True)
        return deleted

    async def _send_mod_alert(
        self,
        guild: nextcord.Guild,
        interaction: nextcord.Interaction,
        target_message: nextcord.Message,
        messages: List[RecentMessage],
        deleted: int,
    ) -> None:
        log_channel = None
        log_channel_id = self.bot.settings.get(SETTINGS_KEY_LOG_CHANNEL)
        if log_channel_id is not None:
            log_channel = guild.get_channel(log_channel_id)
            if log_channel is None:
                try:
                    log_channel = await guild.fetch_channel(log_channel_id)
                except Exception:
                    log_channel = None
        if log_channel is None:
            log_channel = getattr(interaction, "channel", None)
        if log_channel is None:
            self.bot.logger.warning("No channel available for the anti-scam moderator alert")
            return

        channel_ids = sorted({message.channel_id for message in messages})
        channel_mentions = ", ".join(f"<#{channel_id}>" for channel_id in channel_ids)
        author = target_message.author

        embed = nextcord.Embed(
            title="Scam report",
            description=(
                "The reported message matched the scam criteria. Recent messages were deleted. "
                "Confirm the kick if needed."
            ),
            color=nextcord.Color.red(),
        )
        embed.add_field(name="User", value=f"{author} ({author.id})", inline=False)
        embed.add_field(name="Reporter", value=f"{interaction.user} ({interaction.user.id})", inline=False)
        embed.add_field(name="Channels", value=channel_mentions, inline=False)
        embed.add_field(name="Deleted messages", value=f"{deleted}/{len(messages)}", inline=False)
        jump_url = getattr(target_message, "jump_url", None)
        if jump_url:
            embed.add_field(name="Reported message", value=jump_url, inline=False)

        view = KickConfirmView(self, author.id, str(author))
        await log_channel.send(embed=embed, view=view, allowed_mentions=nextcord.AllowedMentions.none())

    async def handle_report(self, interaction: nextcord.Interaction, message: nextcord.Message):
        await interaction.response.defer(ephemeral=True)

        if not self.bot.settings.setdefault(SETTINGS_KEY_ANTI_SCAM_ENABLED, False):
            await interaction.followup.send("Anti-scam is disabled.", ephemeral=True)
            return

        if message.author.bot:
            await interaction.followup.send("Bots cannot be reported.", ephemeral=True)
            return

        now = _utcnow()
        self._prune_cache(now)

        reporter_id = interaction.user.id
        last_report = self.last_report_at.get(reporter_id)
        if last_report is not None and now - last_report < REPORT_COOLDOWN:
            await interaction.followup.send(
                "You are reporting too quickly. Try again in a minute.", ephemeral=True
            )
            return
        self.last_report_at[reporter_id] = now

        media_count = self._reported_media_count(interaction, message)
        if media_count < OFFENDING_EMBED_COUNT:
            await interaction.followup.send("Thanks for the report. No action was taken.", ephemeral=True)
            return

        guild = interaction.guild or message.guild
        if guild is None:
            await interaction.followup.send("Thanks for the report. No action was taken.", ephemeral=True)
            return

        author_id = message.author.id
        last_action = self.last_action_at.get(author_id)
        if last_action is not None and now - last_action < REPORT_COOLDOWN:
            await interaction.followup.send(
                "Thanks for the report. This user is already being handled.", ephemeral=True
            )
            return

        if await self._is_moderator(guild, message.author):
            await interaction.followup.send("Thanks for the report. No action was taken.", ephemeral=True)
            return

        scam_messages = self._find_scam_messages(message, media_count)
        if not scam_messages:
            await interaction.followup.send("Thanks for the report. No action was taken.", ephemeral=True)
            return

        self.last_action_at[author_id] = now
        deleted = await self._delete_messages(guild, scam_messages, message)
        await self._send_mod_alert(guild, interaction, message, scam_messages, deleted)
        await interaction.followup.send(
            "Scam detected. The messages were removed and moderators were notified.", ephemeral=True
        )

    @nextcord.message_command(name="Report Scam", guild_ids=GUILDS)
    async def report_scam(self, interaction: nextcord.Interaction, message: nextcord.Message):
        await self.handle_report(interaction, message)

    @nextcord.slash_command(name="anti_scam", description="Enable or disable scam report handling", guild_ids=GUILDS)
    async def set_anti_scam(
        self,
        interaction: nextcord.Interaction,
        status: str = nextcord.SlashOption(name="status", choices=["enable", "disable"]),
    ):
        await interaction.response.defer()
        await self.apply_anti_scam_status(interaction, status)

    async def apply_anti_scam_status(self, interaction: nextcord.Interaction, status: str):
        enabled = status == "enable"
        self.bot.settings[SETTINGS_KEY_ANTI_SCAM_ENABLED] = enabled
        self.bot.save_and_reload_settings()
        if enabled:
            await interaction.followup.send(
                f"Anti-scam enabled: Members can report messages with {OFFENDING_EMBED_COUNT}+ embeds or "
                f"attachments. A report is acted on when the author posted in {OFFENDING_CHANNEL_COUNT}+ channels "
                f"within {OFFENDING_TIME_WINDOW.seconds} seconds. Moderators confirm kicks."
            )
        else:
            await interaction.followup.send("Anti-scam disabled.")

    @staticmethod
    def _can_confirm(interaction: nextcord.Interaction) -> bool:
        permissions = getattr(interaction.user, "guild_permissions", None)
        return bool(permissions is not None and permissions.kick_members)

    async def confirm_kick(self, interaction: nextcord.Interaction, author_id: int, author_name: str):
        if not self._can_confirm(interaction):
            await interaction.response.send_message(
                "You need the Kick Members permission to confirm a scam kick.", ephemeral=True
            )
            return

        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("This action must be used in a server.", ephemeral=True)
            return

        member = await self._get_member(guild, author_id)
        if member is not None and _is_moderator_roles(member.roles):
            await interaction.response.send_message("Moderators cannot be kicked.", ephemeral=True)
            return

        target = member if member is not None else nextcord.Object(id=author_id)
        try:
            await guild.kick(target, reason=f"Scam confirmed by {interaction.user}")
        except nextcord.Forbidden:
            await interaction.response.send_message("I do not have permission to kick this user.", ephemeral=True)
            return
        except nextcord.NotFound:
            await interaction.response.send_message("This user is no longer in the server.", ephemeral=True)
            return
        except nextcord.HTTPException as error:
            await interaction.response.send_message(f"Failed to kick the user: {error}", ephemeral=True)
            return

        original = getattr(interaction.message, "content", "") or ""
        await interaction.response.edit_message(
            content=f"{original}\nKicked **{author_name}** by {interaction.user.mention}.".strip(),
            view=None,
        )

    async def dismiss_report(self, interaction: nextcord.Interaction):
        if not self._can_confirm(interaction):
            await interaction.response.send_message(
                "You need the Kick Members permission to dismiss a scam report.", ephemeral=True
            )
            return

        original = getattr(interaction.message, "content", "") or ""
        await interaction.response.edit_message(
            content=f"{original}\nDismissed by {interaction.user.mention}.".strip(),
            view=None,
        )


def setup(bot):
    bot.add_cog(AntiScamCommands(bot))
