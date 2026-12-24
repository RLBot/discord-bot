import nextcord
from nextcord import Interaction
from nextcord.ext import commands

import requests

from bot import RLBotDiscordBot
from config import GUILDS
from settings import SETTINGS_PATH, load_settings, SETTINGS_KEY_COMMANDS, \
    SETTINGS_KEY_WHITELISTED_CLIPS_DOMAINS, SETTINGS_KEY_LOG_CHANNEL


class AdminCommands(commands.Cog):
    def __init__(self, bot: RLBotDiscordBot):
        self.bot = bot

    @nextcord.slash_command(name="log_channel_set", description="Sets channel for log messages", guild_ids=GUILDS)
    async def log_channel_set(self, interaction: Interaction, channel: nextcord.TextChannel):
        await interaction.response.defer()
        self.bot.settings[SETTINGS_KEY_LOG_CHANNEL] = channel.id
        self.bot.save_and_reload_settings()
        await interaction.followup.send(f'Log channel set to {channel.mention}')


    @nextcord.slash_command(name="settings_get", description="Get the settings for the bot!", guild_ids=GUILDS)
    async def give_settings(self, interaction: Interaction):
        await interaction.response.defer()
        await interaction.followup.send(file=nextcord.File(SETTINGS_PATH))

    @nextcord.slash_command(name="settings_set", description="Set the settings for the bot!", guild_ids=GUILDS)
    async def take_settings(self, interaction: Interaction, attachment: nextcord.Attachment):
        await interaction.response.defer()
        url = attachment.url
        r = requests.get(url, allow_redirects=True)

        with open(SETTINGS_PATH, 'wb') as f:
            f.write(r.content)
        self.bot.settings = load_settings()

        await interaction.followup.send('Settings updated')

    @nextcord.slash_command(name="whitelist_domain", description="Whitelist a given domain (blank to list all domains)", guild_ids=GUILDS)
    async def whitelist_domain(self, interaction: Interaction, domain: str = None):
        await interaction.response.defer()

        if domain not in self.bot.settings.setdefault(SETTINGS_KEY_WHITELISTED_CLIPS_DOMAINS, []):
            self.bot.settings[SETTINGS_KEY_WHITELISTED_CLIPS_DOMAINS].append(domain)
            self.bot.save_and_reload_settings()
            current_domains = "\n".join(self.bot.settings[SETTINGS_KEY_WHITELISTED_CLIPS_DOMAINS])
            await interaction.followup.send(f'Domain added.\nCurrent domains:\n```{current_domains}```')
        else:
            current_domains = "\n".join(self.bot.settings[SETTINGS_KEY_WHITELISTED_CLIPS_DOMAINS])
            await interaction.followup.send(f'Domain is already whitelisted.\nCurrent domains:\n```{current_domains}```')


def setup(bot):
    bot.add_cog(AdminCommands(bot))
