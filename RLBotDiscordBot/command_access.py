import nextcord
from nextcord.errors import ApplicationCheckFailure

from config import BOT_COMMANDS_CHANNEL_NAME

PRIVATE_COMMANDS = frozenset(
    {
        # Admin / settings
        "log_channel_set",
        "settings_get",
        "settings_set",
        "whitelist_domain",
        # Tags (formerly command_*)
        "tag add",
        "tag delete",
        # FAQ
        "faq set",
        "faq add",
        "faq edit",
        "faq delete",
        "faq swap",
        "faq refresh",
        # Presence
        "presence list",
        "presence add",
        "presence delete",
        # Anti-scam
        "anti_scam",
    }
)


def get_command_name(interaction: nextcord.Interaction):
    command = getattr(interaction, "application_command", None)
    if command is None:
        return None
    return getattr(command, "qualified_name", None) or getattr(command, "name", None)


def is_private_command(command_name: str) -> bool:
    return command_name.split()[0] in PRIVATE_COMMANDS


def _channel_name_matches(channel, expected: str) -> bool:
    name = getattr(channel, "name", None)
    return isinstance(name, str) and name.lower() == expected.lower()


def is_allowed_private_channel(channel, channel_name: str = BOT_COMMANDS_CHANNEL_NAME) -> bool:
    if _channel_name_matches(channel, channel_name):
        return True
    parent = getattr(channel, "parent", None)
    return _channel_name_matches(parent, channel_name)


async def check_private_command_channel(interaction: nextcord.Interaction) -> bool:
    command_name = get_command_name(interaction)
    if command_name is None or not is_private_command(command_name):
        return True
    if is_allowed_private_channel(getattr(interaction, "channel", None)):
        return True

    root_name = command_name.split()[0]
    message = f"`/{root_name}` can only be used in #{BOT_COMMANDS_CHANNEL_NAME}."
    await interaction.response.send_message(message, ephemeral=True)
    raise ApplicationCheckFailure(message)
