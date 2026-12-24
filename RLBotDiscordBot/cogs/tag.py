import nextcord
from nextcord.ext import commands
from nextcord import SlashOption, Interaction
from rapidfuzz import process, fuzz

from bot import RLBotDiscordBot

from settings import SETTINGS_KEY_COMMANDS
from config import GUILDS

class Tag(commands.Cog):
    def __init__(self, bot: RLBotDiscordBot):
        self.bot = bot
        self.tags = bot.settings[SETTINGS_KEY_COMMANDS]

    @nextcord.slash_command(description="Retrieve a saved tag", guild_ids=GUILDS)
    async def tag(
        self,
        interaction: nextcord.Interaction): pass

    @tag.subcommand(description="Retrieve a saved tag")
    async def send(
        self,
        interaction: nextcord.Interaction,
        name: str = SlashOption(
            name="name",
            description="The name of the tag",
            required=True,
        ),
    ):
        # maybe they hit enter without giving any input
        if name not in self.tags:
            await interaction.send(f"Tag `{name}` not found.", ephemeral=True)
            return

        await interaction.send(self.tags[name])

    @tag.subcommand(name="add", description="Adds a command!")
    async def add(self, interaction: Interaction, name: str, output: str):
        await interaction.response.defer()
        name = name.lower()
        exists = name in self.bot.settings.setdefault(SETTINGS_KEY_COMMANDS, {})

        if exists:
            previous_out = self.bot.settings[SETTINGS_KEY_COMMANDS][name]

        self.bot.settings[SETTINGS_KEY_COMMANDS][name] = output
        self.bot.save_and_reload_settings()

        if exists:
            edited_text = 'Previous output:\n' + previous_out + '\nCommand edited.'
            await interaction.followup.send(edited_text)
        else:
            await interaction.followup.send(f'Command added: {name}\nOutput:\n{output}')

    @tag.subcommand(name="delete", description="Deletes a command!")
    async def delete(self, interaction: Interaction, name: str):
        await interaction.response.defer()
        name = name.lower()
        if name in self.bot.settings.setdefault(SETTINGS_KEY_COMMANDS, {}):
            deleted_text = f'Command deleted: {name}\nPrevious output:\n{self.bot.settings[SETTINGS_KEY_COMMANDS][name]}'

            del self.bot.settings[SETTINGS_KEY_COMMANDS][name]
            self.bot.save_and_reload_settings()

            await interaction.followup.send(deleted_text)
            return
        await interaction.followup.send(f"No command named {name} found!")

    @send.on_autocomplete("name")
    @delete.on_autocomplete("name")
    async def tag_autocomplete(self, interaction: nextcord.Interaction, current: str):
        tags = self.bot.settings.get(SETTINGS_KEY_COMMANDS, {})

        choices: dict[str, str] = {}
        for key, output in tags.items():
            preview = " ".join(str(output).splitlines()).strip()
            label = f"{key}: {preview}"
            if len(label) > 100:
                label = label[:97] + "..."
            choices[label] = key

        if not current:
            top_labels = list(choices.keys())[:25]
            await interaction.response.send_autocomplete({label: choices[label] for label in top_labels})
            return

        matches = process.extract(
            current,
            list(choices.keys()),
            scorer=fuzz.WRatio,
            limit=25,
            score_cutoff=50,
        )

        filtered = {match[0]: choices[match[0]] for match in matches}
        await interaction.response.send_autocomplete(filtered)

def setup(bot):
    bot.add_cog(Tag(bot))
