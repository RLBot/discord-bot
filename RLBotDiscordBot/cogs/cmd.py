import nextcord
from nextcord import Interaction
from nextcord.ext import commands

from bot import RLBotDiscordBot
from settings import SETTINGS_KEY_COMMANDS

MAX_AUTOCOMPLETE_CHOICES = 25


def normalize_command_name(name: str) -> str:
    """Normalize a saved command name for case-insensitive lookup without the '!' prefix."""
    return name.lstrip("!").strip().lower()


def find_command(commands: dict, query: str):
    """Return (key, output) for the saved command that matches query, or None."""
    if query in commands:
        return query, commands[query]

    query_lower = query.lower()
    for key, output in commands.items():
        if key.lower() == query_lower:
            return key, output

    normalized_query = normalize_command_name(query)
    for key, output in commands.items():
        if normalize_command_name(key) == normalized_query:
            return key, output

    return None


def autocomplete_commands(commands: dict, query: str, limit: int = MAX_AUTOCOMPLETE_CHOICES):
    """Return up to limit saved command names that match the autocomplete query."""
    normalized_query = normalize_command_name(query or "")
    matches = [key for key in commands if normalized_query in normalize_command_name(key)]
    matches.sort(
        key=lambda key: (
            normalize_command_name(key) != normalized_query,
            not normalize_command_name(key).startswith(normalized_query),
            len(normalize_command_name(key)),
            key.lower(),
        )
    )
    return matches[:limit]


class CmdCommands(commands.Cog):
    def __init__(self, bot: RLBotDiscordBot):
        self.bot = bot

    @nextcord.slash_command(name="cmd", description="Send a saved bot command response")
    async def cmd(
        self,
        interaction: Interaction,
        name: str = nextcord.SlashOption(name="name", description="Saved command to send", autocomplete=True),
    ):
        commands_map = self.bot.settings.setdefault(SETTINGS_KEY_COMMANDS, {})
        found = find_command(commands_map, name)
        if found is None:
            await interaction.response.send_message(f"No saved command named `{name}`.", ephemeral=True)
            return

        _, output = found
        await interaction.response.send_message(output)

    @cmd.on_autocomplete("name")
    async def cmd_autocomplete(self, interaction: Interaction, name: str):
        commands_map = self.bot.settings.setdefault(SETTINGS_KEY_COMMANDS, {})
        await interaction.response.send_autocomplete(autocomplete_commands(commands_map, name or ""))


def setup(bot):
    bot.add_cog(CmdCommands(bot))
