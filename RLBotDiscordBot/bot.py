import logging

import nextcord
from nextcord.errors import ApplicationCheckFailure
from nextcord.ext import commands

from command_access import check_private_command_channel
from config import TOKEN
from settings import load_settings, save_settings, SETTINGS_KEY_COMMANDS, DEFAULT_STATUS_MESSAGE

initial_extensions = (
    'cogs.admin',
    'cogs.calendar',
    'cogs.cycling_presence',
    'cogs.faq',
    'cogs.anti_scam',
    'cogs.tag',
)


class RLBotDiscordBot(commands.Bot):
    def __init__(self):
        self.settings = load_settings()

        intents = nextcord.Intents.default()
        # Discord denied the Message Content intent review for this app.
        # Requesting it causes the gateway to close with code 4014.
        intents.message_content = False
        activity = nextcord.Game(name=DEFAULT_STATUS_MESSAGE)
        super().__init__(command_prefix='!', activity=activity, intents=intents)
        self.add_application_command_check(check_private_command_channel)

        self.logger = logging.getLogger(__name__)
        self.remove_command('help')

        for extension in initial_extensions:
            try:
                self.load_extension(extension)
                self.logger.info(f'Cog loaded: {extension}')
            except Exception as e:
                self.logger.error(f'There was an error loading the extension {extension}. Error: {e}')

    async def on_ready(self):
        self.logger.info(f'{self.user} online! (ID: {self.user.id})')

    async def on_command_error(self, ctx, error: Exception):
        if isinstance(error, commands.CommandNotFound):
            return
        self.logger.exception(error)

    async def on_application_command_error(self, interaction, error: Exception):
        if isinstance(error, ApplicationCheckFailure):
            return
        self.logger.error(
            "Error in application command",
            exc_info=(type(error), error, error.__traceback__),
        )

    def save_and_reload_settings(self):
        save_settings(self.settings)
        self.settings = load_settings()

    def run(self):
        super().run(TOKEN, reconnect=True)
