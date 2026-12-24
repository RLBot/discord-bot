import nextcord
from nextcord import Interaction, SlashOption
from nextcord.ext import commands
from rapidfuzz import fuzz, process

from bot import RLBotDiscordBot
from config import GUILDS
from settings import (
    SETTINGS_KEY_FAQ_CHANNEL,
    SETTINGS_KEY_FAQ_CONTENT,
    SETTINGS_KEY_FAQ_ITEM_ANSWER,
    SETTINGS_KEY_FAQ_ITEM_MSG,
    SETTINGS_KEY_FAQ_ITEM_QUESTION,
)


class FaqCommands(commands.Cog):
    def __init__(self, bot: RLBotDiscordBot):
        self.bot = bot

    def _get_faqs(self) -> list[dict]:
        return self.bot.settings.setdefault(SETTINGS_KEY_FAQ_CONTENT, [])

    def _build_faq_choices(self) -> dict[str, int]:
        faqs = self._get_faqs()
        choices: dict[str, int] = {}
        for i, faq in enumerate(faqs, start=1):
            question = " ".join(str(faq.get(SETTINGS_KEY_FAQ_ITEM_QUESTION, "")).splitlines()).strip()
            label = f"Q{i}: {question}"
            if len(label) > 100:
                label = label[:97] + "..."
            choices[label] = i
        return choices

    async def _faq_autocomplete(self, interaction: Interaction, current: str):
        choices = self._build_faq_choices()
        if not choices:
            await interaction.response.send_autocomplete({})
            return

        query = (current or "").strip()
        if not query:
            top_labels = list(choices.keys())[:25]
            await interaction.response.send_autocomplete({label: choices[label] for label in top_labels})
            return

        matches = process.extract(
            query,
            list(choices.keys()),
            scorer=fuzz.WRatio,
            limit=25,
            score_cutoff=40,
        )
        filtered = {match[0]: choices[match[0]] for match in matches}
        await interaction.response.send_autocomplete(filtered)

    @nextcord.slash_command(name="faq", description="FAQ command group", guild_ids=GUILDS)
    async def faq(self, interaction: Interaction):
        pass

    @faq.subcommand(name="set", description="Update FAQ channel")
    async def set(self, interaction: Interaction, channel: nextcord.TextChannel):
        await interaction.response.defer()
        await self.remove_old_faq_messages(interaction)

        self.bot.settings[SETTINGS_KEY_FAQ_CHANNEL] = channel.id
        await interaction.followup.send(f"FAQ channel was set to {channel.mention}")
        await self._refresh(interaction)

    @faq.subcommand(name="add", description="Add an FAQ")
    async def add(self, interaction: Interaction, question: str, answer: str):
        await interaction.response.defer()

        faqs = self._get_faqs()
        faqs.append({
            SETTINGS_KEY_FAQ_ITEM_QUESTION: question,
            SETTINGS_KEY_FAQ_ITEM_ANSWER: answer,
            SETTINGS_KEY_FAQ_ITEM_MSG: None,
        })

        await self._refresh(interaction)
        await interaction.followup.send(f"Successfully added FAQ:\n**Q{len(faqs)}: {question}**\n{answer}")

    @faq.subcommand(name="edit", description="Edit a FAQ")
    async def edit(
        self,
        interaction: Interaction,
        qid: int = SlashOption(name="qid", description="FAQ to edit", required=True, min_value=1),
        question: str = SlashOption(name="question", description="Updated question", required=True),
        answer: str = SlashOption(name="answer", description="Updated answer", required=True),
    ):
        await interaction.response.defer()

        faqs = self._get_faqs()
        idx = qid - 1
        if not (0 <= idx < len(faqs)):
            await interaction.followup.send(f"Invalid FAQ ID `{qid}`. There are {len(faqs)} FAQs.")
            return

        faq = faqs[idx]
        faq[SETTINGS_KEY_FAQ_ITEM_QUESTION] = question
        faq[SETTINGS_KEY_FAQ_ITEM_ANSWER] = answer

        await self._refresh(interaction)
        await interaction.followup.send(f"Successfully updated FAQ:\n**Q{qid}: {question}**\n{answer}")

    @faq.subcommand(name="delete", description="Delete an FAQ")
    async def delete(
        self,
        interaction: Interaction,
        qid: int = SlashOption(name="qid", description="FAQ to delete", required=True, min_value=1),
    ):
        await interaction.response.defer()

        faqs = self._get_faqs()
        idx = qid - 1
        if not (0 <= idx < len(faqs)):
            await interaction.followup.send(f"Invalid FAQ ID `{qid}`. There are {len(faqs)} FAQs.")
            return

        await self.remove_old_faq_messages(interaction)
        removed = faqs.pop(idx)
        question = removed[SETTINGS_KEY_FAQ_ITEM_QUESTION]
        answer = removed[SETTINGS_KEY_FAQ_ITEM_ANSWER]

        await self._refresh(interaction)
        await interaction.followup.send(
            f'Successfully removed FAQ:\n"**Q{qid}: {question}**\n{answer}"'
        )

    @faq.subcommand(name="swap", description="Swap two FAQs")
    async def swap(
        self,
        interaction: Interaction,
        qid1: int = SlashOption(name="qid1", description="First FAQ", required=True, min_value=1),
        qid2: int = SlashOption(name="qid2", description="Second FAQ", required=True, min_value=1),
    ):
        await interaction.response.defer()

        faqs = self._get_faqs()
        idx1, idx2 = qid1 - 1, qid2 - 1

        if not (0 <= idx1 < len(faqs)):
            await interaction.followup.send(f"Invalid `qid1` `{qid1}`. There are {len(faqs)} FAQs.")
            return
        if not (0 <= idx2 < len(faqs)):
            await interaction.followup.send(f"Invalid `qid2` `{qid2}`. There are {len(faqs)} FAQs.")
            return
        if idx1 == idx2:
            await interaction.followup.send("Both FAQ IDs are the same; nothing changed.")
            return

        faqs[idx1], faqs[idx2] = faqs[idx2], faqs[idx1]
        await self._refresh(interaction)
        await interaction.followup.send(f"Successfully swapped Q{qid1} and Q{qid2}")


    @edit.on_autocomplete("qid")
    @delete.on_autocomplete("qid")
    async def faq_qid_autocomplete(self, interaction: Interaction, current: str):
        await self._faq_autocomplete(interaction, current)

    @swap.on_autocomplete("qid1")
    @swap.on_autocomplete("qid2")
    async def faq_swap_autocomplete(self, interaction: Interaction, current: str):
        await self._faq_autocomplete(interaction, current)

    @faq.subcommand(name="refresh", description="Refresh FAQs")
    async def refresh(self, interaction: Interaction):
        await interaction.response.defer()
        await self._refresh(interaction)
        await interaction.followup.send("FAQ refreshed")

    async def _refresh(self, interaction: Interaction):
        await self.remove_old_faq_messages(interaction)

        faq_channel_id = self.bot.settings.get(SETTINGS_KEY_FAQ_CHANNEL)
        if faq_channel_id is None:
            await interaction.followup.send("FAQ channel is not set. Use `/faq set` to set it.")
            return
        faq_channel = interaction.guild.get_channel(faq_channel_id) if interaction.guild else None
        if faq_channel is None:
            await interaction.followup.send("FAQ channel does not exist. Use `/faq set` to set it.")
            return

        faqs = self._get_faqs()
        for i, faq in enumerate(faqs):
            question = faq[SETTINGS_KEY_FAQ_ITEM_QUESTION]
            answer = faq[SETTINGS_KEY_FAQ_ITEM_ANSWER]
            embed = nextcord.Embed()
            embed.colour = nextcord.Color.from_rgb(25,133,29)
            embed.title = f"Q{i + 1}: {question}"
            embed.description = answer
            # msg = await faq_channel.send(f"## Q{i + 1}: {question}\n{answer}\n")
            msg = await faq_channel.send(embed=embed)
            faq[SETTINGS_KEY_FAQ_ITEM_MSG] = msg.id

        self.bot.save_and_reload_settings()

    async def remove_old_faq_messages(self, interaction: Interaction):
        faq_channel_id = self.bot.settings.get(SETTINGS_KEY_FAQ_CHANNEL)
        if faq_channel_id is None or interaction.guild is None:
            return

        faq_channel = interaction.guild.get_channel(faq_channel_id)
        if faq_channel is None:
            return

        faqs = self._get_faqs()
        for faq in faqs:
            msg_id = faq.get(SETTINGS_KEY_FAQ_ITEM_MSG)
            if msg_id is None:
                continue
            try:
                msg = await faq_channel.fetch_message(msg_id)
                await msg.delete()
            except nextcord.NotFound:
                pass
            except Exception:
                pass
            finally:
                faq[SETTINGS_KEY_FAQ_ITEM_MSG] = None



def setup(bot):
    bot.add_cog(FaqCommands(bot))
    